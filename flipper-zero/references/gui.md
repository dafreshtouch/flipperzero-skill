# GUI: ViewPort, Canvas, Input, ViewDispatcher, Scenes, Modules

**What's here:** everything needed to put pixels on the 128x64 monochrome screen and react to the
D-pad + OK + Back: choosing an architecture, which thread runs which callback, the Canvas API,
input semantics, ViewDispatcher + SceneManager apps, custom Views with models, the stock modules
(with string-ownership rules), icons, and a complete multi-scene skeleton.
**Read when:** writing or debugging any `.fap` that has a UI. All C code below compiled with ufbt
against official SDK 1.5.1 (API 88.2); the ViewPort demo, the module snippets and the skeleton also
compiled against Momentum mntm-012 and Unleashed unlshd-095. Nothing was run on hardware.

## Contents
1. [Choosing an architecture](#1-choosing-an-architecture)
2. [Threads: who calls your callbacks](#2-threads-who-calls-your-callbacks)
3. [ViewPort apps](#3-viewport-apps)
4. [Canvas drawing](#4-canvas-drawing)
5. [Input events](#5-input-events)
6. [ViewDispatcher + SceneManager](#6-viewdispatcher--scenemanager)
7. [Custom View with a model](#7-custom-view-with-a-model)
8. [Stock modules](#8-stock-modules)
9. [Icons and images](#9-icons-and-images)
10. [Complete skeleton](#10-complete-skeleton)
11. [Variant notes (Momentum / Unleashed)](#11-variant-notes-momentum--unleashed)
12. [Gotcha checklist](#12-gotcha-checklist)

---

## 1. Choosing an architecture

| Approach | Use for | Trade-off |
|---|---|---|
| Dialogs API (`<dialogs/dialogs.h>`: `dialog_message_show`, `dialog_file_browser_show`) | One-off message, yes/no question, file picker | Blocking call, no custom UI |
| Raw **ViewPort** + Canvas | Games, visualizers, one custom full-screen display | Full control and your own loop; you write all navigation and widgets |
| **ViewHolder** + one View/module | A single stock screen (e.g. a scrolling `TextBox`) | Little boilerplate; one view at a time; you need your own wait/exit mechanism |
| **ViewDispatcher + SceneManager** | Menu-driven, multi-screen apps (nearly all official apps) | Most boilerplate; gets you stock modules, a back-stack and an event loop |

Rule of thumb: more than one screen, or any stock module (menu, keyboard, settings list) means
ViewDispatcher + SceneManager. A game whose only screen is a canvas uses a ViewPort. A game that also
needs menus puts its playfield in a custom View (section 7) inside a ViewDispatcher.

Sources: `firmware: documentation/app_dev/app_dev_gui.md`, `applications/examples/example_view_dispatcher/`,
`example_view_holder/`, `example_images/` (ViewPort), `applications/main/gpio/` (scenes).

## 2. Threads: who calls your callbacks

| Callback | Runs on |
|---|---|
| ViewPort draw and input callbacks | GUI service thread, holding the ViewPort mutex **and** the global GUI lock |
| View draw callback (any container) | GUI thread; receives the already-locked model |
| View input/enter/exit/custom callbacks under **ViewDispatcher** | The thread that called `view_dispatcher_run()` (input is queued, then replayed there) |
| View input callback under **ViewHolder** | GUI thread |
| Dispatcher custom/navigation/tick callbacks, scene `on_enter/on_event/on_exit` | Dispatcher thread |
| Module callbacks (submenu item, variable-item change/enter, text input result, widget button, dialog_ex result) | Whoever runs the view's input, so the dispatcher thread under ViewDispatcher |
| Popup timeout, `IconAnimation` update, `FuriTimer` callbacks | Timer service thread |
| `FuriEventLoopTimer` created on `view_dispatcher_get_event_loop()` | Dispatcher thread |

Why it matters:
- The GUI thread renders every app plus the status bar. While your draw/input callback runs nothing
  redraws, and in a ViewPort input callback the GUI lock is held. `furi_delay_ms`, storage I/O,
  waiting on a full queue, or taking a mutex owned by a thread that is itself waiting on the GUI
  freezes the device or deadlocks it. So draw callbacks must only read state and draw. Input
  callbacks should copy the event out and return.
- The GUI lock is a non-recursive mutex. Calling `gui_add_view_port`/`gui_remove_view_port` (or
  `view_dispatcher_add/remove_view` on an attached dispatcher) from a draw callback or a
  ViewPort/ViewHolder input callback deadlocks.
- Draw (GUI thread) and your logic (your thread) touch the same data concurrently. Protect it with
  a `FuriMutex` (ViewPort) or a `ViewModelTypeLocking` model (View).
- Anything on a timer thread should only post an event (`view_dispatcher_send_custom_event`,
  `furi_message_queue_put`, `view_port_update`). All three are thread-safe.

## 3. ViewPort apps

Compiled example: move a dot with the D-pad, Back exits. Source: `firmware: applications/examples/example_images/`.

```c
#include <furi.h>
#include <gui/gui.h>
#include <gui/elements.h>
#include <input/input.h>

typedef struct {
    FuriMutex* mutex; // draw_cb runs on the GUI thread, the loop on ours
    int32_t x, y;
    uint32_t ticks;
} GameState;

static void draw_cb(Canvas* canvas, void* ctx) {
    GameState* st = ctx;
    furi_mutex_acquire(st->mutex, FuriWaitForever);
    canvas_draw_frame(canvas, 0, 0, 128, 64);
    canvas_draw_disc(canvas, st->x, st->y, 3);
    char buf[16];
    snprintf(buf, sizeof(buf), "t=%lu", st->ticks);
    furi_mutex_release(st->mutex);
    canvas_set_font(canvas, FontSecondary);
    canvas_draw_str_aligned(canvas, 125, 3, AlignRight, AlignTop, buf);
}

static void input_cb(InputEvent* event, void* ctx) {
    FuriMessageQueue* queue = ctx;
    furi_message_queue_put(queue, event, FuriWaitForever); // copy out, return fast
}

int32_t vpdemo_main(void* p) {
    UNUSED(p);
    GameState st = {.x = 64, .y = 32};
    st.mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    FuriMessageQueue* queue = furi_message_queue_alloc(8, sizeof(InputEvent));

    ViewPort* vp = view_port_alloc();
    view_port_draw_callback_set(vp, draw_cb, &st);
    view_port_input_callback_set(vp, input_cb, queue);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, vp, GuiLayerFullscreen);

    for(bool running = true; running;) {
        InputEvent ev;
        // 100 ms timeout doubles as a crude game tick
        if(furi_message_queue_get(queue, &ev, 100) == FuriStatusOk) {
            if(ev.key == InputKeyBack && ev.type == InputTypeShort) {
                running = false;
            } else if(ev.type == InputTypePress || ev.type == InputTypeRepeat) {
                furi_mutex_acquire(st.mutex, FuriWaitForever);
                if(ev.key == InputKeyUp && st.y > 4) st.y -= 2;
                if(ev.key == InputKeyDown && st.y < 59) st.y += 2;
                if(ev.key == InputKeyLeft && st.x > 4) st.x -= 2;
                if(ev.key == InputKeyRight && st.x < 123) st.x += 2;
                furi_mutex_release(st.mutex);
            }
        }
        furi_mutex_acquire(st.mutex, FuriWaitForever);
        st.ticks++;
        furi_mutex_release(st.mutex);
        view_port_update(vp); // never call this while holding a lock draw_cb needs
    }

    view_port_enabled_set(vp, false);
    gui_remove_view_port(gui, vp);
    view_port_free(vp);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(queue);
    furi_mutex_free(st.mutex);
    return 0;
}
```

Key facts:
- **Layers.** `GuiLayerFullscreen` hides the status bar and gives you 128x64. `GuiLayerWindow` keeps
  the status bar and gives you a 128x51 area whose canvas origin is already offset below it.
  `GuiLayerDesktop` and `GuiLayerStatusBar*` are for system services. Only the topmost *enabled*
  ViewPort of the highest occupied layer is drawn and receives input.
- **`view_port_update()` only signals.** The GUI thread redraws later. Before every redraw the canvas
  is reset: cleared, `ColorBlack`, `FontSecondary`, left-to-right. So `canvas_clear()` in a draw
  callback is harmless but unnecessary, and fonts/colors never carry over between frames.
- **Lockup warning.** `view_port_update()` waits only 2 ticks for the ViewPort mutex and then logs
  `ViewPort lockup`. That happens if you call it while holding a lock that your draw callback is
  blocked on. Release your state mutex first, as above.
- **Teardown order:** `view_port_enabled_set(vp,false)` → `gui_remove_view_port()` →
  `view_port_free()` → `furi_record_close(RECORD_GUI)`. `view_port_free()` `furi_check`s that the port
  is no longer attached to the GUI, so freeing first crashes.
- **Full queue blocks the GUI.** `put(..., FuriWaitForever)` in the input callback blocks the GUI thread
  if your loop stops draining the queue. Size it (8 is typical) and keep the loop responsive.
- **Steady ticks.** For ticks that stay regular under input, run a `FuriEventLoop`: subscribe the
  queue with `furi_event_loop_subscribe_message_queue` and add a `furi_event_loop_timer_alloc`
  periodic timer. See `firmware: applications/examples/example_event_loop/`.
- **Rotation.** `view_port_set_orientation(vp, ViewPortOrientationVertical)` gives a 64x128 canvas,
  and the keys are remapped to match.

## 4. Canvas drawing

Origin (0,0) is top-left; x is 0..127, y is 0..63. Coordinates are `int32_t`, and u8g2 clips anything
off-screen. Header: `<gui/canvas.h>` (included by `gui/gui.h`); helpers are in `<gui/elements.h>`.

### Fonts (`canvas_set_font`)
| Font | Glyphs (u8g2 font) | Cap height / line step | Use |
|---|---|---|---|
| `FontPrimary` | bold Helvetica 8 (`helvB08_tr`) | 8 / 12 px | Titles, headers |
| `FontSecondary` | `haxrcorp4089_tr` | 7 / 11 px | Body text (the default after reset) |
| `FontKeyboard` | monospace `profont11_mr` | 7 / 11 px | Hex dumps, aligned columns |
| `FontBigNumbers` | `profont22_tn` | 15 / 18 px | Big counters. **Digits and a few punctuation marks only**; letters draw nothing |

All fonts cover ASCII only: UTF-8 such as `°` or Cyrillic renders as nothing. Get metrics with
`canvas_current_font_height(canvas)`, `canvas_get_font_params(canvas, font)->leading_default`,
`canvas_string_width(canvas, str)` and `canvas_glyph_width(canvas, ch)`. To use your own u8g2 font,
call `canvas_set_custom_u8g2_font(canvas, u8g2_font_array)` (`firmware: applications/examples/example_custom_font/`).

### Text
- `canvas_draw_str(canvas, x, y, str)`: **y is the baseline**, not the top. Text drawn at y=0 is
  invisible. A NULL `str` is ignored.
- `canvas_draw_str_aligned(canvas, x, y, horizontal, vertical, str)`: horizontal must be
  `AlignLeft/AlignCenter/AlignRight` and vertical `AlignTop/AlignCenter/AlignBottom`. Any other
  value (e.g. `AlignTop` as horizontal) hits `furi_crash()`. `AlignTop` puts the cap top at y,
  `AlignBottom` puts the baseline at y, and `AlignCenter` centers the cap height on y.
- Multiline text, wrapping and markup are in `elements.h` (below). `canvas_draw_str` does not
  interpret `\n`.

### Shapes, colors, bitmaps
| Call | Notes |
|---|---|
| `canvas_draw_dot(c,x,y)` / `canvas_draw_line(c,x1,y1,x2,y2)` | |
| `canvas_draw_box(c,x,y,w,h)` / `canvas_draw_frame(c,x,y,w,h)` | Filled / outline rectangle |
| `canvas_draw_rbox(c,x,y,w,h,r)` / `canvas_draw_rframe(c,x,y,w,h,r)` | Rounded corners. u8g2 requires `w,h >= 2*(r+1)` |
| `canvas_draw_circle(c,x,y,r)` / `canvas_draw_disc(c,x,y,r)` | Outline / filled, centered on x,y |
| `canvas_draw_triangle(c,x,y,base,height,CanvasDirection)` | |
| `canvas_set_color(c, ColorBlack / ColorWhite / ColorXOR)` | Black sets pixels, White clears them, XOR inverts what is underneath. `canvas_invert_color(c)` swaps black and white |
| `canvas_draw_icon(c,x,y,&I_name)` | Compiled-in image (section 9). x,y is the top-left corner |
| `canvas_draw_icon_ex(c,x,y,&I_name,IconRotation90)` | Rotation 0/90/180/270 |
| `canvas_draw_icon_animation(c,x,y,anim)` | Current frame of an `IconAnimation*` |
| `canvas_draw_xbm(c,x,y,w,h,bits)` | Raw XBM: rows padded to whole bytes, LSB is the leftmost pixel |
| `canvas_set_bitmap_mode(c,true)` | Transparent bitmaps: only set bits are drawn |
| `canvas_width(c)` / `canvas_height(c)` | Respects layer and orientation |

### elements.h helpers
| Helper | Draws |
|---|---|
| `elements_button_left/center/right(c,"Text")` | Standard 12 px tall soft-key labels on the bottom row, drawn in the current font (use `FontSecondary`). Keep content above y=51 |
| `elements_button_up/down(c,"Text")` | Top-left / top-right variants |
| `elements_multiline_text_aligned(c,x,y,h,v,text)` / `elements_multiline_text(c,x,y,text)` | Text containing `\n` |
| `elements_text_box(c,x,y,w,h,h_align,v_align,text,strip_to_dots)` | Word-wrapped box; markup `\e#bold\e#`, `\e*mono\e*`, `\e!inverse\e!` |
| `elements_scrollbar(c,pos,total)` / `elements_scrollbar_pos(c,x,y,h,pos,total)` | 3 px scrollbar at the right edge / at a position |
| `elements_frame`, `elements_slightly_rounded_frame/box`, `elements_bold_rounded_frame`, `elements_bubble`, `elements_bubble_str` | Decorative frames |
| `elements_progress_bar(c,x,y,w,0.0f..1.0f)` / `elements_progress_bar_with_text(...,"40%")` | |
| `elements_string_fit_width(c,furi_str,w)` / `elements_scrollable_text_line(...)` | Truncate with ellipsis / marquee |

Compiled fragment (the icons come from section 9):
```c
static const uint8_t arrow_xbm[] = {0x18, 0x3C, 0x7E, 0xFF, 0x18, 0x18, 0x18, 0x18}; // 8x8, LSB = leftmost

void showcase_draw(Canvas* canvas, IconAnimation* anim) {
    canvas_set_font(canvas, FontPrimary);                  // bold, ~8 px cap height
    canvas_draw_str(canvas, 2, 10, "Title");               // y = baseline!
    canvas_set_font(canvas, FontSecondary);
    canvas_draw_str_aligned(canvas, 64, 32, AlignCenter, AlignCenter, "centered");
    uint16_t w = canvas_string_width(canvas, "centered");
    canvas_draw_line(canvas, 64 - w / 2, 38, 64 + w / 2, 38);
    canvas_draw_rframe(canvas, 80, 12, 30, 14, 3);         // rounded outline
    canvas_set_color(canvas, ColorXOR);                    // invert what's underneath
    canvas_draw_box(canvas, 0, 28, 128, 9);
    canvas_set_color(canvas, ColorBlack);
    canvas_draw_icon(canvas, 2, 50, &I_heart_8x8);
    canvas_draw_icon_ex(canvas, 12, 50, &I_heart_8x8, IconRotation90);
    canvas_draw_icon_animation(canvas, 22, 50, anim);
    canvas_set_bitmap_mode(canvas, true);                  // only set bits drawn
    canvas_draw_xbm(canvas, 32, 50, 8, 8, arrow_xbm);
    canvas_set_bitmap_mode(canvas, false);
    elements_button_center(canvas, "OK");
    elements_scrollbar(canvas, 2, 5);
}
```

## 5. Input events

```c
typedef struct { uint32_t sequence; /* union */ InputKey key; InputType type; } InputEvent;
// InputKey:  InputKeyUp, InputKeyDown, InputKeyRight, InputKeyLeft, InputKeyOk, InputKeyBack
// InputType: InputTypePress, InputTypeRelease, InputTypeShort, InputTypeLong, InputTypeRepeat
```

Order of events (from `firmware: applications/services/input/input.c`; timer period 150 ms):
- **Tap:** `Press` → `Short` → `Release`. `Short` is published just *before* `Release`, and only if
  the key was released before the long-press threshold.
- **Hold:** `Press` → `Long` (about 300 ms) → `Repeat` every ~150 ms → `Release`. **No `Short`.**
- Every `Press` gets a matching `Release`. The GUI and ViewDispatcher track keys held down and
  deliver the whole press to the ViewPort/View that saw the `Press`, dropping orphan
  Short/Long/Repeat events. In practice the press that launched your app (OK in the menu) never
  reaches you.

Conventions:
- Buttons and menu actions fire on `Short`.
- Movement in games uses `Press` + `Repeat`, so held keys auto-repeat.
- `Long` is for a secondary action.
- **Back `Short` means back or exit.** ViewDispatcher treats an unconsumed Back `Short` *or* `Long`
  as navigation.
- For logging, use `input_get_key_name(key)` and `input_get_type_name(type)`.

## 6. ViewDispatcher + SceneManager

A **View** draws and handles input for one screen. The **ViewDispatcher** owns one fullscreen
ViewPort, a registry of Views by `uint32_t` id, and a `FuriEventLoop` that runs on your thread.
The **SceneManager** is a back-stack of scene ids, each scene having `on_enter`, `on_event` and
`on_exit` handlers. Typically scenes *share* the module instances: `on_enter` configures a module
and switches to it, and `on_exit` resets it.

### 6.1 Lifecycle (exact order; see the skeleton in section 10)
1. `furi_record_open(RECORD_GUI)`
2. `view_dispatcher_alloc()`. Do this **on the thread that will call `view_dispatcher_run`**: the
   event loop is bound to its allocating thread and `furi_check`s it.
3. `scene_manager_alloc(&handlers, app)`
4. `view_dispatcher_set_event_callback_context(vd, app)`, then `..._set_custom_event_callback(vd, cb)`
   and `..._set_navigation_event_callback(vd, cb)`
5. `view_dispatcher_attach_to_gui(vd, gui, ViewDispatcherTypeFullscreen)` (`...TypeWindow` keeps the
   status bar)
6. Allocate the modules and Views, then call `view_dispatcher_add_view(vd, id, module_get_view(m))`
   for each. Reusing an id `furi_check`s; adding the same View under two ids is allowed.
7. `scene_manager_next_scene(sm, FirstScene)`
8. `view_dispatcher_run(vd)` blocks until `view_dispatcher_stop()`
9. `view_dispatcher_remove_view()` for **every** id. `view_dispatcher_free()` `furi_check`s that
   none are left.
10. `view_dispatcher_free(vd)` (also detaches from the GUI) → `scene_manager_free(sm)` → free the modules → `furi_record_close(RECORD_GUI)`

`view_dispatcher_enable_queue()` is **deprecated and a no-op** (`FURI_DEPRECATED`, it only produces a
compiler warning). The queue is always on in official firmware, Momentum and Unleashed, so delete
the call from old code. Avoid `view_dispatcher_check_id()`. In current firmware source it returns
true when the id is *free*, the opposite of its doc comment, and Momentum does not export it.

### 6.2 Scene tables: the X-macro pattern (as in every official app)
`scenes/myapp_scene_config.h`, one line per scene `(prefix, name, Id)`:
```c
ADD_SCENE(myapp, menu, Menu)
ADD_SCENE(myapp, counter, Counter)
ADD_SCENE(myapp, about, About)
```
`scenes/myapp_scene.h` (deliberately no include guard around the config include):
```c
#pragma once
#include <gui/scene_manager.h>

// Scene ids: MyAppSceneMenu, MyAppSceneCounter, ..., MyAppSceneNum
#define ADD_SCENE(prefix, name, id) MyAppScene##id,
typedef enum {
#include "myapp_scene_config.h"
    MyAppSceneNum,
} MyAppScene;
#undef ADD_SCENE

extern const SceneManagerHandlers myapp_scene_handlers;

// Prototypes: myapp_scene_<name>_on_enter / _on_event / _on_exit
#define ADD_SCENE(prefix, name, id)                                               \
    void prefix##_scene_##name##_on_enter(void* context);                         \
    bool prefix##_scene_##name##_on_event(void* context, SceneManagerEvent event); \
    void prefix##_scene_##name##_on_exit(void* context);
#include "myapp_scene_config.h"
#undef ADD_SCENE
```
`scenes/myapp_scene.c`:
```c
#include "myapp_scene.h"

#define ADD_SCENE(prefix, name, id) prefix##_scene_##name##_on_enter,
static void (*const myapp_on_enter_handlers[])(void*) = {
#include "myapp_scene_config.h"
};
#undef ADD_SCENE

#define ADD_SCENE(prefix, name, id) prefix##_scene_##name##_on_event,
static bool (*const myapp_on_event_handlers[])(void*, SceneManagerEvent) = {
#include "myapp_scene_config.h"
};
#undef ADD_SCENE

#define ADD_SCENE(prefix, name, id) prefix##_scene_##name##_on_exit,
static void (*const myapp_on_exit_handlers[])(void*) = {
#include "myapp_scene_config.h"
};
#undef ADD_SCENE

const SceneManagerHandlers myapp_scene_handlers = {
    .on_enter_handlers = myapp_on_enter_handlers,
    .on_event_handlers = myapp_on_event_handlers,
    .on_exit_handlers = myapp_on_exit_handlers,
    .scene_num = MyAppSceneNum,
};
```
Each scene then lives in `scenes/myapp_scene_<name>.c` and defines the three functions. ufbt
compiles every `.c` under the app folder, subfolders included.

### 6.3 Event flow
- **Custom event.** A module callback calls `view_dispatcher_send_custom_event(vd, id)`. The id is
  queued, then on the dispatcher thread the current View's custom callback gets it first. If that
  doesn't consume it, your custom-event callback runs, which calls
  `scene_manager_handle_custom_event(sm, id)`, which calls the current scene's `on_event` with
  `{SceneManagerEventTypeCustom, id}`.
- **Back.** The current View's input callback returns false for Back. If the View has a previous
  callback, the dispatcher switches to the view it returns. Otherwise your navigation callback calls
  `scene_manager_handle_back_event(sm)`, which runs `on_event({SceneManagerEventTypeBack})`. If that
  returns false, `scene_manager_previous_scene()` pops: the old scene's `on_exit` runs, then the
  previous scene's `on_enter`. On the **first** scene the pop runs its `on_exit` and returns false,
  your navigation callback returns false, and the dispatcher stops, so the app exits.

Why route actions through custom events instead of switching scenes inside the module callback?
It keeps every navigation decision in one place (`on_event`). It also defers the switch until the
module has finished processing the key: some modules call you while holding their model lock
(variable_item_list's enter callback, for example), and your `on_exit` will reset that same module.

| SceneManager call | Effect |
|---|---|
| `scene_manager_next_scene(sm, id)` | `on_exit(current)`, push `id`, `on_enter(id)` |
| `scene_manager_previous_scene(sm)` | Pop the current scene, `on_exit` it, `on_enter` the previous one. Returns false if nothing was left |
| `scene_manager_search_and_switch_to_previous_scene(sm, id)` | Pop back to an earlier `id`, discarding the scenes in between (e.g. "Saved" popup → back to the list) |
| `scene_manager_search_and_switch_to_previous_scene_one_of(sm, ids, n)` | Same, for the first match among several ids |
| `scene_manager_search_and_switch_to_another_scene(sm, id)` | Keep only the first scene, then push `id` |
| `scene_manager_has_previous_scene(sm, id)` / `scene_manager_get_current_scene(sm)` | Queries |
| `scene_manager_set_scene_state(sm, id, u32)` / `get_scene_state` | One `uint32_t` per scene that survives exit/enter. Typically the submenu cursor |
| `scene_manager_stop(sm)` | Calls `on_exit` of the current scene without popping it. To quit from code: `scene_manager_stop(sm); view_dispatcher_stop(vd);` |

`view_dispatcher_switch_to_view(vd, VIEW_NONE)` also stops the dispatcher.

### 6.4 Ticks, timers, background threads
- **Tick.** `view_dispatcher_set_tick_event_callback(vd, cb, period_ms)` with
  `cb → scene_manager_handle_tick_event(sm)` delivers `SceneManagerEventTypeTick` to the current
  scene. It is a low-priority idle tick: it is skipped while the loop is busy, so it is not
  monotonic. It requires the dispatcher to own its loop (`view_dispatcher_alloc`, not
  `view_dispatcher_alloc_ex`).
- **Regular timing.** Attach a timer to the dispatcher's loop. Its callback runs on the dispatcher
  thread, so it may touch views and models like any scene code. Compiled:
  ```c
  app->timer = furi_event_loop_timer_alloc(
      view_dispatcher_get_event_loop(app->view_dispatcher),
      myapp_timer_callback,           // void cb(void* context)
      FuriEventLoopTimerTypePeriodic,
      app);
  furi_event_loop_timer_start(app->timer, furi_ms_to_ticks(1000));
  // teardown, BEFORE view_dispatcher_free(): the loop furi_check()s that no timers remain
  furi_event_loop_timer_free(app->timer);
  ```
  Never call `furi_event_loop_run()` on the dispatcher's loop yourself; `view_dispatcher_run()`
  already does.
- **Worker threads.** Talk to the UI only through `view_dispatcher_send_custom_event()`, which is
  thread-safe. It blocks while the dispatcher's 16-entry queue is full. Never flood it *from the
  dispatcher thread itself*: if the queue fills there, nothing is left to drain it.

## 7. Custom View with a model

This is the compiled `views/counter_view.c` used by the skeleton. Left/Right change a number and OK
calls back into the scene. Source pattern: `firmware: applications/main/gpio/views/gpio_test.c`.

```c
// views/counter_view.h
#pragma once
#include <gui/view.h>

typedef struct CounterView CounterView;
typedef void (*CounterViewCallback)(void* context);

CounterView* counter_view_alloc(void);
void counter_view_free(CounterView* cv);
View* counter_view_get_view(CounterView* cv);
void counter_view_set_count(CounterView* cv, int32_t count);
void counter_view_set_ok_callback(CounterView* cv, CounterViewCallback cb, void* context);
```
```c
// views/counter_view.c
#include "counter_view.h"
#include <furi.h>
#include <gui/elements.h>

struct CounterView {
    View* view;
    CounterViewCallback ok_callback; // set by the scene, called on OK short press
    void* ok_context;
};

typedef struct {
    int32_t count;
} CounterViewModel;

// GUI thread. `model` arrives already locked; do not call with_view_model here.
static void counter_view_draw(Canvas* canvas, void* model) {
    CounterViewModel* m = model;
    char buf[12];
    snprintf(buf, sizeof(buf), "%ld", m->count);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str_aligned(canvas, 64, 2, AlignCenter, AlignTop, "Counter");
    canvas_set_font(canvas, FontBigNumbers); // digits and a few symbols only
    canvas_draw_str_aligned(canvas, 64, 30, AlignCenter, AlignCenter, buf);
    canvas_set_font(canvas, FontSecondary);
    elements_button_left(canvas, "-1");
    elements_button_center(canvas, "Reset");
    elements_button_right(canvas, "+1");
}

// ViewDispatcher thread (the one in view_dispatcher_run). Return true = consumed.
static bool counter_view_input(InputEvent* event, void* context) {
    CounterView* cv = context;
    if((event->type == InputTypeShort || event->type == InputTypeRepeat) &&
       (event->key == InputKeyLeft || event->key == InputKeyRight)) {
        int32_t delta = (event->key == InputKeyRight) ? 1 : -1;
        with_view_model(cv->view, CounterViewModel * m, { m->count += delta; }, true);
        return true;
    }
    if(event->type == InputTypeShort && event->key == InputKeyOk) {
        if(cv->ok_callback) cv->ok_callback(cv->ok_context);
        return true;
    }
    return false; // Back etc. -> ViewDispatcher navigation -> scene manager
}

CounterView* counter_view_alloc(void) {
    CounterView* cv = malloc(sizeof(CounterView)); // furi malloc: zeroed, never NULL
    cv->view = view_alloc();
    view_allocate_model(cv->view, ViewModelTypeLocking, sizeof(CounterViewModel));
    view_set_context(cv->view, cv); // passed to input/enter/exit/custom callbacks
    view_set_draw_callback(cv->view, counter_view_draw);
    view_set_input_callback(cv->view, counter_view_input);
    return cv;
}

void counter_view_free(CounterView* cv) {
    view_free(cv->view); // also frees the model
    free(cv);
}

View* counter_view_get_view(CounterView* cv) {
    return cv->view;
}

void counter_view_set_count(CounterView* cv, int32_t count) {
    with_view_model(cv->view, CounterViewModel * m, { m->count = count; }, true);
}

void counter_view_set_ok_callback(CounterView* cv, CounterViewCallback cb, void* context) {
    cv->ok_callback = cb;
    cv->ok_context = context;
}
```

Rules:
- **The two callbacks get different pointers.** The draw callback receives the **model**. The
  input, enter, exit and custom callbacks receive the **context** set with `view_set_context()`.
  Mixing them up compiles fine and crashes at runtime.
- **Model type.** `ViewModelTypeLocking` guards the model with a recursive mutex, needed because
  draw runs on the GUI thread while input/scene code runs on yours. Use `ViewModelTypeLockFree`
  only for data where a torn read is harmless. `view_allocate_model` can be called once per View.
  The model starts zeroed.
- **`with_view_model(view, Type * name, { code }, update)`** locks the model, runs the code, unlocks,
  and redraws if `update` is true (a runtime bool is fine). It is a plain macro, so **never
  `return`, `break` or `goto` out of the block**: the unlock is skipped, and the next redraw blocks
  the GUI thread forever. Compute inside the block and return after it.
- **Input return value.** Return `true` to consume the event. Return `false` for keys you don't
  handle, especially Back, so the dispatcher can navigate.
- `view_set_enter_callback` / `view_set_exit_callback` start and stop per-view resources (timers,
  animations). `view_tie_icon_animation(view, anim)` makes an `IconAnimation` redraw the View on
  each frame.
- `view_set_previous_callback(view, cb)` returns a view id to go back to without scenes. `VIEW_NONE`
  exits, and `VIEW_IGNORE` (the default when unset) defers to the navigation callback. Leave it
  unset when using SceneManager.
- **Freeing.** `view_free()` frees the model too. Remove the View from the dispatcher before freeing it.

## 8. Stock modules

All live in `<gui/modules/*.h>`, are exported in all three SDKs, and follow one pattern:
`x_alloc()`, `x_get_view()`, configure, `x_reset()` (in `on_exit`), `x_free()`.

| Module | Purpose | Key calls | String ownership |
|---|---|---|---|
| `submenu` | Vertical text menu | `submenu_add_item(m,label,index,cb,ctx)`, `submenu_set_header`, `submenu_set_selected_item`, `submenu_get_selected_item`, `submenu_change_item_label`, `submenu_add_item_ex` (callback gets every `InputType`) | label, header **copied** |
| `variable_item_list` | Settings rows with `< value >` | `variable_item_list_add(l,label,count,change_cb,ctx)` → `VariableItem*`, `variable_item_set_current_value_index/text`, `variable_item_get_context`, `variable_item_list_set_enter_callback` (non-NULL callback required, `furi_check`) | label **NOT copied**; value text copied |
| `widget` | Composable static screen | `widget_add_string_element`, `_string_multiline_`, `_text_box_`, `_text_scroll_`, `_button_`, `_icon_`, `_rect_`, `_circle_`, `_line_element`; `widget_reset` | copied |
| `dialog_ex` | Header, text, icon, up to 3 soft buttons | `dialog_ex_set_header/text/icon`, `_set_left/center/right_button_text`, `_set_result_callback(d, cb(DialogExResult,ctx))`, `_set_context` | copied |
| `popup` | Message with optional auto-dismiss | `popup_set_header/text/icon`, `popup_set_callback`, `popup_set_context`, `popup_set_timeout(ms)`, `popup_enable_timeout` | **NOT copied** |
| `text_input` | On-screen keyboard | `text_input_set_result_callback(t,cb,ctx,buf,size,clear_default)`, `_set_header_text`, `_set_validator`, `_set_minimum_length` | header **NOT copied**; edits *your* `buf` in place |
| `byte_input` | Hex byte editor | `byte_input_set_result_callback(b,done_cb,changed_cb,ctx,bytes,count)`, `_set_header_text` | header **NOT copied**; edits `bytes` in place |
| `number_input` | Signed integer entry | `number_input_set_result_callback(n,cb(ctx,int32_t),ctx,current,min,max)`, `_set_header_text` | copied |
| `date_time_input` | Edit a `DateTime` | `date_time_input_set_result_callback(d,changed_cb,done_cb,ctx,DateTime*)`, `_set_editable_fields(d,y,mo,d,h,mi,s)` | edits your struct |
| `text_box` | Scrollable read-only text | `text_box_set_text`, `_set_font(TextBoxFontText/Hex)`, `_set_focus(TextBoxFocusStart/End)` | **NOT copied** (keep the `FuriString` alive) |
| `loading` | Hourglass animation | `loading_alloc/get_view/free` only | consumes *all* keys, Back included |
| `menu` | Icon menu (like the main menu) | `menu_add_item(m,label,icon,index,cb,ctx)`, `menu_set_selected_item` | |
| `button_menu` | Grid of buttons | `button_menu_add_item(m,label,index,cb,type,ctx)`, `_set_header`, `_set_selected_item` | |
| `button_panel` | Icon buttons in a matrix | `button_panel_reserve`, `button_panel_add_item`, `_add_label`, `_add_icon` | |
| `file_browser` | Embedded file browser view | `file_browser_alloc(FuriString* result)`, `_configure`, `_start`, `_set_callback`. Usually simpler: `dialog_file_browser_show()` | |
| `empty_screen` | Blank View | alloc/get_view/free | |

"NOT copied" means the module stores your pointer and reads it on every redraw. A stack buffer
that goes out of scope draws garbage or crashes. Use string literals, app-struct fields or a
`FuriString` that outlives the screen.

Submenu and widget are shown in the skeleton (section 10). The rest of these snippets are scene
code compiled against the skeleton's `MyApp`, extended with
`VariableItemList* var_list; TextInput* text_input; Popup* popup; uint8_t level; char name[24];`
plus matching view ids and events.

**variable_item_list:** an option row plus an action row:
```c
static const char* const level_names[] = {"Low", "Mid", "High"};

static void level_changed(VariableItem* item) { // Left/Right on the row
    MyApp* app = variable_item_get_context(item);
    app->level = variable_item_get_current_value_index(item);
    variable_item_set_current_value_text(item, level_names[app->level]); // copied
}

static void settings_enter_callback(void* context, uint32_t index) { // OK on any row
    MyApp* app = context;
    if(index == 1) view_dispatcher_send_custom_event(app->view_dispatcher, MyAppEventEditName);
}

void myapp_scene_settings_on_enter(void* context) {
    MyApp* app = context;
    VariableItem* item = variable_item_list_add(app->var_list, "Level", 3, level_changed, app);
    variable_item_set_current_value_index(item, app->level);
    variable_item_set_current_value_text(item, level_names[app->level]); // not set = blank
    variable_item_list_add(app->var_list, "Edit name", 0, NULL, NULL); // 0 values: action row
    variable_item_list_set_enter_callback(app->var_list, settings_enter_callback, app);
    view_dispatcher_switch_to_view(app->view_dispatcher, MyAppViewSettings);
}
// on_exit: variable_item_list_reset(app->var_list);
```

**text_input:** the keyboard writes into your buffer *as the user types*. Back leaves the partial
edit in place. If you need cancel semantics, edit a scratch copy and commit it in the result
callback. The result callback fires on the Save key once at least the minimum length is entered.
```c
static void name_done(void* context) { // Save key pressed
    MyApp* app = context;
    view_dispatcher_send_custom_event(app->view_dispatcher, MyAppEventNameDone);
}

void myapp_scene_name_on_enter(void* context) {
    MyApp* app = context;
    text_input_set_header_text(app->text_input, "Enter name"); // pointer kept, not copied
    text_input_set_result_callback(
        app->text_input, name_done, app, app->name, sizeof(app->name), true);
    view_dispatcher_switch_to_view(app->view_dispatcher, MyAppViewTextInput);
}
// on_exit: text_input_reset(app->text_input);
```
The last argument, `clear_default_text = true`, means the first key press replaces the
pre-filled text instead of appending to it. The maximum length is `size - 1`.

**popup with timeout.** The timer starts when the view is *entered*, so configure it before
`switch_to_view`. `popup_reset()` clears the callback and the timeout, so set them on every enter.
The callback runs on the **timer thread** on timeout, or on the input path for any short key press,
so it only posts an event:
```c
static void saved_popup_callback(void* context) { // timeout (timer thread) or any short key
    MyApp* app = context;
    view_dispatcher_send_custom_event(app->view_dispatcher, MyAppEventPopupDone);
}

void myapp_scene_saved_on_enter(void* context) {
    MyApp* app = context;
    popup_set_header(app->popup, "Saved", 64, 20, AlignCenter, AlignCenter); // NOT copied
    popup_set_text(app->popup, app->name, 64, 36, AlignCenter, AlignCenter);
    popup_set_context(app->popup, app);
    popup_set_callback(app->popup, saved_popup_callback);
    popup_set_timeout(app->popup, 1500);
    popup_enable_timeout(app->popup); // timer starts when the view is entered
    view_dispatcher_switch_to_view(app->view_dispatcher, MyAppViewPopup);
}

bool myapp_scene_saved_on_event(void* context, SceneManagerEvent event) {
    MyApp* app = context;
    if(event.type == SceneManagerEventTypeCustom && event.event == MyAppEventPopupDone) {
        // pop Saved and Name off the stack in one go
        return scene_manager_search_and_switch_to_previous_scene(
            app->scene_manager, MyAppSceneSettings);
    }
    return false;
}
// on_exit: popup_reset(app->popup);
```

**widget buttons** (`widget_add_button_element`): the `ButtonCallback(GuiButtonType, InputType, ctx)`
fires for **every** input type of that key: Press, Short, Release, Long and Repeat. Without a
filter on `InputTypeShort` your action runs two or three times. The same applies to
`submenu_add_item_ex` and `button_menu`. `dialog_ex` sends Press/Release results only after
`dialog_ex_enable_extended_events()`.

**ViewHolder** (single View, no dispatcher; `firmware: applications/examples/example_view_holder/`):
`view_holder_alloc()` → `view_holder_attach_to_gui(vh, gui)` (fullscreen) →
`view_holder_set_view(vh, view)` → `view_holder_set_back_callback(vh, cb, ctx)` (called on an
unconsumed Back Short) → block your thread (e.g. on a `FuriApiLock` or a queue) →
`view_holder_set_view(vh, NULL)` → `view_holder_free(vh)`, which `furi_check`s that the view is
NULL → free the module. View input callbacks run on the GUI thread here. Never call
`view_holder_set_view` from one, because it busy-waits for the current key to be released.

## 9. Icons and images

- **Manifest.** `fap_icon_assets="images"` in `application.fam` (the ufbt template already sets it).
  Every `images/<name>.png` becomes `const Icon I_<name>` in the generated header `<appid>_icons.h`,
  which you include as `#include "<appid>_icons.h"`. Dashes in file names become underscores.
  Example: `images/heart_8x8.png` → `canvas_draw_icon(canvas, x, y, &I_heart_8x8)`.
- **Format.** Draw icons in pure black and white. The converter (`scripts/flipper/assets/icon.py`)
  does PIL `convert("1")`: color/gray images get dithered and **alpha is ignored**, so a
  transparent pixel takes its RGB value, which is often black. Flatten onto white. Black pixels
  are drawn; white pixels are left unset, or erase if drawn over content without
  `canvas_set_bitmap_mode(canvas, true)`.
- **Animations.** Make a subfolder `images/<name>/` containing a text file `frame_rate`
  (frames/s, e.g. `4`) and frames `frame_00.png, frame_01.png, …`. Frames are sorted by file name
  and must all be the same size. The result is `const Icon A_<name>`. To play it:
  ```c
  IconAnimation* anim = icon_animation_alloc(&A_spinner_8x8);
  icon_animation_set_update_callback(anim, anim_update_cb, vp); // timer thread: call view_port_update(vp)
  icon_animation_start(anim);
  // draw: canvas_draw_icon_animation(canvas, x, y, anim);
  icon_animation_stop(anim); icon_animation_free(anim);
  ```
  In a custom View, use `view_tie_icon_animation(view, anim)` instead of the update callback, and
  start/stop the animation in the View's enter/exit callbacks. `canvas_draw_icon(&A_x)` draws
  frame 0 only.
- **App icon.** `fap_icon="myapp.png"` must be exactly **10x10** and at most 32 bytes compressed;
  the build fails otherwise. It is shown in the Apps browser.
- **Firmware icons.** Official firmware and Unleashed do **not** export their built-in icons to apps
  (no `I_*` symbols in `api_symbols.csv`). Ship your own PNGs. Momentum exports about 260 of them;
  see section 11.

## 10. Complete skeleton

Submenu → Counter (custom View from section 7) or About (widget) → Back returns, and Back on the
menu exits. It uses the scene files from section 6.2 and the view from section 7. Compiled
unchanged with ufbt against official 1.5.1, Momentum mntm-012 and Unleashed unlshd-095.

```
myapp/
  application.fam   myapp.png (10x10)   images/   myapp.h   myapp.c
  scenes/myapp_scene_config.h  myapp_scene.h  myapp_scene.c          (section 6.2)
  scenes/myapp_scene_menu.c  myapp_scene_counter.c  myapp_scene_about.c
  views/counter_view.h  counter_view.c                               (section 7)
```

```python
# application.fam
App(
    appid="myapp",
    name="My App",
    apptype=FlipperAppType.EXTERNAL,
    entry_point="myapp_main",
    requires=["gui"],
    stack_size=2 * 1024,
    fap_category="Tools",
    fap_icon="myapp.png",        # 10x10 1-bit PNG
    fap_icon_assets="images",    # -> generated myapp_icons.h
)
```

```c
// myapp.h
#pragma once
#include <furi.h>
#include <gui/gui.h>
#include <gui/view_dispatcher.h>
#include <gui/scene_manager.h>
#include <gui/modules/submenu.h>
#include <gui/modules/widget.h>
#include "views/counter_view.h"
#include "scenes/myapp_scene.h"

typedef enum { // View ids registered with the ViewDispatcher
    MyAppViewMenu,
    MyAppViewCounter,
    MyAppViewAbout,
} MyAppView;

typedef enum { // Custom events (uint32_t) delivered to the current scene's on_event
    MyAppEventShowCounter,
    MyAppEventShowAbout,
    MyAppEventCounterReset,
    MyAppEventAboutDone,
} MyAppEvent;

typedef struct {
    Gui* gui;
    ViewDispatcher* view_dispatcher;
    SceneManager* scene_manager;
    Submenu* submenu;
    CounterView* counter;
    Widget* widget;
} MyApp;
```

```c
// myapp.c
#include "myapp.h"

static bool myapp_custom_event_callback(void* context, uint32_t event) {
    MyApp* app = context;
    return scene_manager_handle_custom_event(app->scene_manager, event);
}

static bool myapp_back_event_callback(void* context) {
    MyApp* app = context;
    // false (Back on the first scene) makes the ViewDispatcher stop -> app exits
    return scene_manager_handle_back_event(app->scene_manager);
}

static MyApp* myapp_alloc(void) {
    MyApp* app = malloc(sizeof(MyApp));
    app->gui = furi_record_open(RECORD_GUI);

    app->view_dispatcher = view_dispatcher_alloc();
    app->scene_manager = scene_manager_alloc(&myapp_scene_handlers, app);
    view_dispatcher_set_event_callback_context(app->view_dispatcher, app);
    view_dispatcher_set_custom_event_callback(app->view_dispatcher, myapp_custom_event_callback);
    view_dispatcher_set_navigation_event_callback(app->view_dispatcher, myapp_back_event_callback);
    view_dispatcher_attach_to_gui(app->view_dispatcher, app->gui, ViewDispatcherTypeFullscreen);

    app->submenu = submenu_alloc();
    view_dispatcher_add_view(app->view_dispatcher, MyAppViewMenu, submenu_get_view(app->submenu));
    app->counter = counter_view_alloc();
    view_dispatcher_add_view(
        app->view_dispatcher, MyAppViewCounter, counter_view_get_view(app->counter));
    app->widget = widget_alloc();
    view_dispatcher_add_view(app->view_dispatcher, MyAppViewAbout, widget_get_view(app->widget));
    return app;
}

static void myapp_free(MyApp* app) {
    // Every added view must be removed first: view_dispatcher_free() furi_check()s it.
    view_dispatcher_remove_view(app->view_dispatcher, MyAppViewMenu);
    view_dispatcher_remove_view(app->view_dispatcher, MyAppViewCounter);
    view_dispatcher_remove_view(app->view_dispatcher, MyAppViewAbout);
    view_dispatcher_free(app->view_dispatcher); // also detaches from the GUI
    scene_manager_free(app->scene_manager);
    submenu_free(app->submenu);
    counter_view_free(app->counter);
    widget_free(app->widget);
    furi_record_close(RECORD_GUI);
    free(app);
}

int32_t myapp_main(void* p) {
    UNUSED(p);
    MyApp* app = myapp_alloc();
    scene_manager_next_scene(app->scene_manager, MyAppSceneMenu);
    view_dispatcher_run(app->view_dispatcher); // blocks until view_dispatcher_stop()
    myapp_free(app);
    return 0;
}
```

```c
// scenes/myapp_scene_menu.c
#include "../myapp.h"

static void myapp_scene_menu_callback(void* context, uint32_t index) {
    MyApp* app = context;
    view_dispatcher_send_custom_event(app->view_dispatcher, index); // index == MyAppEvent
}

void myapp_scene_menu_on_enter(void* context) {
    MyApp* app = context;
    submenu_set_header(app->submenu, "My App");
    submenu_add_item(app->submenu, "Counter", MyAppEventShowCounter, myapp_scene_menu_callback, app);
    submenu_add_item(app->submenu, "About", MyAppEventShowAbout, myapp_scene_menu_callback, app);
    // Restore the cursor when we come back to this scene
    submenu_set_selected_item(
        app->submenu, scene_manager_get_scene_state(app->scene_manager, MyAppSceneMenu));
    view_dispatcher_switch_to_view(app->view_dispatcher, MyAppViewMenu);
}

bool myapp_scene_menu_on_event(void* context, SceneManagerEvent event) {
    MyApp* app = context;
    if(event.type != SceneManagerEventTypeCustom) return false; // Back -> exit app
    scene_manager_set_scene_state(app->scene_manager, MyAppSceneMenu, event.event);
    if(event.event == MyAppEventShowCounter) {
        scene_manager_next_scene(app->scene_manager, MyAppSceneCounter);
    } else if(event.event == MyAppEventShowAbout) {
        scene_manager_next_scene(app->scene_manager, MyAppSceneAbout);
    }
    return true;
}

void myapp_scene_menu_on_exit(void* context) {
    MyApp* app = context;
    submenu_reset(app->submenu); // on_enter re-adds the items
}
```

```c
// scenes/myapp_scene_counter.c
#include "../myapp.h"

static void myapp_scene_counter_ok_callback(void* context) {
    MyApp* app = context;
    view_dispatcher_send_custom_event(app->view_dispatcher, MyAppEventCounterReset);
}

void myapp_scene_counter_on_enter(void* context) {
    MyApp* app = context;
    counter_view_set_ok_callback(app->counter, myapp_scene_counter_ok_callback, app);
    view_dispatcher_switch_to_view(app->view_dispatcher, MyAppViewCounter);
}

bool myapp_scene_counter_on_event(void* context, SceneManagerEvent event) {
    MyApp* app = context;
    if(event.type == SceneManagerEventTypeCustom && event.event == MyAppEventCounterReset) {
        counter_view_set_count(app->counter, 0);
        return true;
    }
    return false; // Back not consumed -> scene manager pops to the menu
}

void myapp_scene_counter_on_exit(void* context) {
    MyApp* app = context;
    counter_view_set_ok_callback(app->counter, NULL, NULL);
}
```

```c
// scenes/myapp_scene_about.c
#include "../myapp.h"

static void myapp_scene_about_button_callback(GuiButtonType button, InputType type, void* context) {
    MyApp* app = context;
    // Widget buttons get EVERY input type (Press, Release, Short, Long, Repeat): filter.
    if(button == GuiButtonTypeCenter && type == InputTypeShort) {
        view_dispatcher_send_custom_event(app->view_dispatcher, MyAppEventAboutDone);
    }
}

void myapp_scene_about_on_enter(void* context) {
    MyApp* app = context;
    widget_add_string_element(
        app->widget, 64, 0, AlignCenter, AlignTop, FontPrimary, "My App v0.1");
    widget_add_text_scroll_element(
        app->widget, 0, 12, 128, 38, "Left/Right: change counter\nOK: reset\nBack: return");
    widget_add_button_element(
        app->widget, GuiButtonTypeCenter, "Done", myapp_scene_about_button_callback, app);
    view_dispatcher_switch_to_view(app->view_dispatcher, MyAppViewAbout);
}

bool myapp_scene_about_on_event(void* context, SceneManagerEvent event) {
    MyApp* app = context;
    if(event.type == SceneManagerEventTypeCustom && event.event == MyAppEventAboutDone) {
        return scene_manager_previous_scene(app->scene_manager);
    }
    return false;
}

void myapp_scene_about_on_exit(void* context) {
    MyApp* app = context;
    widget_reset(app->widget); // elements are re-added on next enter
}
```

To extend it, add a line to `myapp_scene_config.h`, create `scenes/myapp_scene_<name>.c` with the
three handlers, add a view id plus an `add_view`/`remove_view` pair, and add any new event ids.

## 11. Variant notes (Momentum / Unleashed)

Verified by diffing `targets/f7/api_symbols.csv` (only `+` rows are callable) and the SDK headers of
official 1.5.1 (API 88.2), Momentum mntm-012 (API 87.1) and Unleashed unlshd-095 (API 88.26).
Everything used in the code above exists with identical signatures in all three.

**Unleashed** is a strict superset of the official GUI API. Extras:
- `view_dispatcher_show_loading(vd)`: a built-in spinner until the next view switch. It consumes all
  keys.
- `loading_set_text`, `loading_set_progress`, `loading_reset_progress`
- `canvas_set_orientation` / `canvas_get_orientation`, `canvas_current_font_width`,
  `canvas_draw_icon_bitmap`
- `elements_scrollable_text_line_str`
- `submenu_add_lockable_item`, `submenu_remove_item`, `submenu_set_orientation`
- `variable_item_list_get`, `variable_item_set_locked`
- `menu_set_style`, `button_panel_reset_selection`
- `gui_set_lockdown_inhibit`, `gui_is_lockdown`
- `file_browser_worker_set_folder_error_callback`

**Momentum** is *missing* four official functions: `canvas_get_buffer`, `canvas_get_buffer_size`,
`gui_view_port_send_to_back` and `view_dispatcher_check_id`. Also,
`widget_add_text_box_element()` returns `WidgetElement*` instead of `void`, which is source-compatible
as long as you ignore the result. Momentum-only additions:
- `canvas_current_font_width`, `canvas_draw_icon_animation_ex` (scaled), `canvas_draw_overlay`
- `elements_scrollbar_horizontal`, `elements_scrollable_text_line_centered`
- `submenu_add_lockable_item`, `submenu_remove_item`, `submenu_set_orientation`
- `variable_item_list_get`, `variable_item_list_set_header`, `variable_item_set_locked`
- `menu_get_selected_item`, `text_input_show_illegal_symbols`
- `gui_set_hide_statusbar`, `gui_set_lockdown_inhibit`, `gui_is_lockdown`
- `file_browser_set_select_right`, plus file-browser-worker filter helpers
- ASCII keyboard input: `AsciiEvent`, `view_port_ascii_callback_set`, `view_set_ascii_callback`
- About 264 exported firmware icons (`I_ButtonCenter_7x7`, `I_Ok_btn_9x9`, `I_back_10px`, `A_Loading_24`, …)

Common to both: the `Font` enum gains `FontBatteryPercent` *after* `FontBigNumbers`, so the four
standard font values are unchanged. `submenu_remove_item` also exists in official firmware
*dev* (API 88.5) but not in release 1.5.1.

Portability rule: anything listed above as variant-only breaks the official build (and vice versa
for the four functions Momentum lacks). Guard such calls behind your own build flag or avoid them.
Build each variant's `.fap` with that variant's SDK; API-version compatibility is covered in the
build reference.

## 12. Gotcha checklist

| Symptom | Cause / fix |
|---|---|
| UI freezes, or the whole device hangs | Blocking work or `furi_delay_ms` in a ViewPort draw/input callback (GUI thread). Queue the event and do the work in your loop |
| Freeze after some key press in a custom View | `return`/`break` inside a `with_view_model` block left the model locked |
| `furi_check` crash on exit | Views still registered at `view_dispatcher_free()`; `view_port_free()` before `gui_remove_view_port()`; `view_holder_free()` with a view still set; event-loop timer not freed before `view_dispatcher_free()` |
| `furi_crash` in draw | Wrong `Align` axis in `canvas_draw_str_aligned` (e.g. `AlignTop` as horizontal) |
| Text invisible or clipped at the top | `canvas_draw_str` y is the baseline; use `AlignTop` or y ≥ font height |
| Garbage text / crash after leaving a function | Passed a stack buffer to `popup_set_*`, `text_box_set_text`, `text_input_set_header_text`, `byte_input_set_header_text` or a `variable_item_list_add` label (stored by pointer) |
| Action runs 2–3 times per press | Widget button / `submenu_add_item_ex` / `button_menu` callbacks get every `InputType`; filter `InputTypeShort` |
| Action never fires on a long press | You only handle `Short`; a hold produces `Long`/`Repeat`, never `Short` |
| Back does nothing in a custom View | The input callback returned `true` for Back |
| Popup never closes | Timeout set before `popup_reset()` or after `switch_to_view`, or `popup_enable_timeout()` forgotten |
| Variable item shows an empty value | `variable_item_set_current_value_text()` not called after `variable_item_list_add` |
| Blank big numbers | `FontBigNumbers` has digits/punctuation only |
| Image drawn as a black blob | Transparent PNG: alpha is ignored. Flatten onto white |
| `ViewPort lockup` in the log | `view_port_update()` called while holding a mutex the draw callback waits on |
| Deprecation warning for `view_dispatcher_enable_queue` | Delete the call; the queue is always on |
