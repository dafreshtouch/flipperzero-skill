# GUI: ViewPort, Canvas, Input, ViewDispatcher, Scenes, Modules

**What's here:** how to draw on the 128x64 monochrome screen and handle the D-pad, OK and Back. It covers choosing an architecture, which thread runs each callback, the Canvas API, input semantics, ViewDispatcher + SceneManager apps, custom Views, the stock modules (including which strings they copy), icons, and a complete multi-scene skeleton.

**Read when:** you are writing or debugging any `.fap` with a UI.

**Build status:** all C code below compiled with ufbt against official SDK 1.5.1 (API 88.2). The ViewPort demo, the module snippets and the skeleton also compiled against Momentum mntm-012 and Unleashed unlshd-095. None of it was run on hardware.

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
| Dialogs API (`<dialogs/dialogs.h>`: `dialog_message_show`, `dialog_file_browser_show`) | One-off message, yes/no question, file picker | Blocks the caller; no custom UI |
| Raw **ViewPort** + Canvas | Games, visualizers, one custom full-screen display | Full control and your own loop, but you write all navigation and widgets |
| **ViewHolder** + one View/module | A single stock screen, e.g. a scrolling `TextBox` | Little boilerplate; one view at a time; you provide the wait/exit mechanism |
| **ViewDispatcher + SceneManager** | Menu-driven, multi-screen apps (nearly all official apps) | Most boilerplate; you get stock modules, a back-stack and an event loop |

Rule of thumb: if the app has more than one screen or uses any stock module (menu, keyboard, settings list), use ViewDispatcher + SceneManager. If it is a pure-canvas game, use a ViewPort. If it is a game that also needs menus, put the playfield in a custom View (§7) inside a ViewDispatcher.

Sources (firmware tree): `documentation/app_dev/app_dev_gui.md`, `applications/examples/example_view_dispatcher/`, `example_view_holder/`, `example_images/` (ViewPort), `applications/main/gpio/` (scenes).

## 2. Threads: who calls your callbacks

| Callback | Runs on |
|---|---|
| ViewPort draw and input callbacks | GUI thread, holding the ViewPort mutex **and** the global GUI lock |
| View draw callback (in any container) | GUI thread; it receives the already-locked model |
| View input/enter/exit/custom callbacks under **ViewDispatcher** | The thread that called `view_dispatcher_run()`. Input is queued and replayed there |
| View input callback under **ViewHolder** | GUI thread |
| Dispatcher custom/navigation/tick callbacks; scene `on_enter`/`on_event`/`on_exit` | Dispatcher thread |
| Module callbacks: submenu item, variable-item change/enter, text input result, widget button, dialog_ex result | Whichever thread runs the view's input, so the dispatcher thread under ViewDispatcher |
| Popup timeout, `IconAnimation` update, `FuriTimer` callbacks | Timer service thread |
| `FuriEventLoopTimer` created on `view_dispatcher_get_event_loop()` | Dispatcher thread |

Why this matters:
- **The GUI thread is shared.** It renders every app plus the status bar. While your draw or input callback runs, nothing redraws. In a ViewPort input callback the GUI lock is also held. So `furi_delay_ms`, storage I/O, waiting on a full queue, or taking a mutex owned by a thread that is waiting on the GUI will freeze or deadlock the device. A draw callback should only read state and draw; an input callback should copy the event out and return.
- **The GUI lock is not recursive.** Calling `gui_add_view_port`/`gui_remove_view_port`, or `view_dispatcher_add/remove_view` on an attached dispatcher, from a draw callback or a ViewPort/ViewHolder input callback deadlocks.
- **Shared state needs a lock.** Draw (GUI thread) and your logic (your thread) touch the same data concurrently. Protect it with a `FuriMutex` (ViewPort) or a `ViewModelTypeLocking` model (View).
- **Timer-thread code should only post.** Use `view_dispatcher_send_custom_event`, `furi_message_queue_put` or `view_port_update`; all are thread-safe.

## 3. ViewPort apps

This compiled example moves a dot with the D-pad; Back exits. Pattern from `applications/examples/example_images/`.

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

- **Layers.** `GuiLayerFullscreen` is 128x64 with no status bar. `GuiLayerWindow` keeps the status bar and gives you 128x51, with the canvas origin already below the bar. Desktop and StatusBar layers are for system services. Only the topmost *enabled* ViewPort of the highest occupied layer is drawn and gets input.
- **Redraws.** `view_port_update()` only signals; the GUI thread redraws later. Each redraw starts from a reset canvas (cleared, `ColorBlack`, `FontSecondary`), so `canvas_clear()` is unnecessary and fonts/colors never carry over between frames. If you call `view_port_update()` while holding a lock that your draw callback is blocked on, it gives up after 2 ticks and logs `ViewPort lockup`.
- **Teardown order:** `view_port_enabled_set(vp,false)` → `gui_remove_view_port()` → `view_port_free()` → `furi_record_close(RECORD_GUI)`. `view_port_free()` `furi_check`s that the port is detached, so freeing it first crashes.
- **Queue.** `put(..., FuriWaitForever)` blocks the GUI thread if your loop stops draining the queue. Size it (8 is typical) and keep the loop responsive.
- **Steady ticks.** Use a `FuriEventLoop`: subscribe the queue with `furi_event_loop_subscribe_message_queue` and add a periodic `furi_event_loop_timer_alloc` (`applications/examples/example_event_loop/`).
- **Rotation.** `view_port_set_orientation(vp, ViewPortOrientationVertical)` gives a 64x128 canvas and remaps the keys.

## 4. Canvas drawing

Origin (0,0) is top-left: x runs 0..127 and y runs 0..63. Coordinates are `int32_t` and u8g2 clips off-screen drawing. Include `<gui/gui.h>` (it pulls in `canvas.h`); the helpers are in `<gui/elements.h>`.

| Font | u8g2 font | Cap height / line step | Use |
|---|---|---|---|
| `FontPrimary` | bold `helvB08_tr` | 8 / 12 px | Titles |
| `FontSecondary` | `haxrcorp4089_tr` | 7 / 11 px | Body text (default after reset) |
| `FontKeyboard` | monospace `profont11_mr` | 7 / 11 px | Hex, columns |
| `FontBigNumbers` | `profont22_tn` | 15 / 18 px | Big counters. **Digits and a few punctuation marks only**; letters draw nothing |

- **Fonts are ASCII-only**: UTF-8 such as `°` or Cyrillic draws nothing. Metrics: `canvas_string_width(c,str)`, `canvas_glyph_width(c,ch)`, `canvas_current_font_height(c)`, `canvas_get_font_params(c,font)->leading_default`. Custom font: `canvas_set_custom_u8g2_font(c, u8g2_font_array)` (`applications/examples/example_custom_font/`).
- `canvas_draw_str(c, x, y, str)`: **y is the baseline**, so text at y=0 is invisible. NULL is ignored and `\n` is not interpreted.
- `canvas_draw_str_aligned(c, x, y, horizontal, vertical, str)`: horizontal takes `AlignLeft/AlignCenter/AlignRight` and vertical takes `AlignTop/AlignCenter/AlignBottom`. The wrong axis (e.g. `AlignTop` as horizontal) hits `furi_crash()`. `AlignTop` puts the cap top at y, `AlignBottom` the baseline, `AlignCenter` the middle of the cap height.

| Call | Notes |
|---|---|
| `canvas_draw_dot(c,x,y)`, `canvas_draw_line(c,x1,y1,x2,y2)` | |
| `canvas_draw_box` / `canvas_draw_frame(c,x,y,w,h)` | Filled / outline |
| `canvas_draw_rbox` / `canvas_draw_rframe(c,x,y,w,h,r)` | Rounded; u8g2 requires `w,h >= 2*(r+1)` |
| `canvas_draw_disc` / `canvas_draw_circle(c,x,y,r)` | Filled / outline, centered on x,y |
| `canvas_draw_triangle(c,x,y,base,height,CanvasDirection)` | |
| `canvas_set_color(c, ColorBlack/ColorWhite/ColorXOR)` | Black sets pixels, White clears them, XOR inverts. `canvas_invert_color(c)` swaps black and white |
| `canvas_draw_icon(c,x,y,&I_name)`, `canvas_draw_icon_ex(c,x,y,&I_name,IconRotation90)` | Compiled-in image (§9); x,y is the top-left |
| `canvas_draw_icon_animation(c,x,y,anim)` | Current frame of an `IconAnimation*` |
| `canvas_draw_xbm(c,x,y,w,h,bits)` | Raw XBM: rows padded to bytes, LSB = leftmost pixel |
| `canvas_set_bitmap_mode(c,true)` | Transparent icons/XBM: only set bits are drawn. The per-frame reset does *not* restore it, and the canvas is shared, so set it back to `false` afterwards |
| `canvas_width(c)`, `canvas_height(c)` | Respects layer and orientation |

| elements.h helper | Draws |
|---|---|
| `elements_button_left/center/right(c,"Txt")`, `elements_button_up/down` | Standard soft-key labels, 12 px tall on the bottom row (up/down go in the top corners). Uses the current font, so set `FontSecondary`, and keep content above y≈51 |
| `elements_multiline_text_aligned(c,x,y,h,v,text)`, `elements_multiline_text(c,x,y,text)` | Text containing `\n` |
| `elements_text_box(c,x,y,w,h,h_al,v_al,text,strip_to_dots)` | Word-wrapped box with markup `\e#bold\e#`, `\e*mono\e*`, `\e!inverse\e!` |
| `elements_scrollbar(c,pos,total)`, `elements_scrollbar_pos(c,x,y,h,pos,total)` | 3 px scrollbar at the right edge / at a given spot |
| `elements_progress_bar(c,x,y,w,0..1.0f)`, `elements_progress_bar_with_text(...,"40%")` | |
| `elements_frame`, `elements_slightly_rounded_frame/box`, `elements_bold_rounded_frame`, `elements_bubble(_str)` | Frames |
| `elements_string_fit_width(c,furi_str,w)`, `elements_scrollable_text_line(...)` | Truncate with ellipsis / marquee |

Compiled fragment (the icons come from §9):
```c
static const uint8_t arrow_xbm[] = {0x18, 0x3C, 0x7E, 0xFF, 0x18, 0x18, 0x18, 0x18}; // 8x8, LSB = leftmost

void showcase_draw(Canvas* canvas, IconAnimation* anim) {
    canvas_set_font(canvas, FontPrimary);                  // bold, ~8 px cap height
    canvas_draw_str(canvas, 2, 10, "Title");               // y = baseline!
    canvas_set_color(canvas, ColorXOR);                    // invert what's underneath
    canvas_draw_box(canvas, 0, 28, 128, 9);
    canvas_set_color(canvas, ColorBlack);
    canvas_draw_icon(canvas, 2, 50, &I_heart_8x8);
    canvas_draw_icon_animation(canvas, 22, 50, anim);
    canvas_set_bitmap_mode(canvas, true);                  // only set bits drawn
    canvas_draw_xbm(canvas, 32, 50, 8, 8, arrow_xbm);
    canvas_set_bitmap_mode(canvas, false);
}
```

## 5. Input events

`InputEvent` has the fields `uint32_t sequence`, `InputKey key` and `InputType type`. Keys: `InputKeyUp/Down/Right/Left/Ok/Back`. Types: `InputTypePress/Release/Short/Long/Repeat`.

Event order (`applications/services/input/input.c`, 150 ms timer):
- **Tap:** `Press` → `Short` → `Release`. `Short` is sent just before `Release`, and only if the key was released before the long-press threshold.
- **Hold:** `Press` → `Long` (≈300 ms) → `Repeat` every ≈150 ms → `Release`. **A hold never produces `Short`.**
- **Pairing:** every `Press` gets its `Release`. The GUI and ViewDispatcher deliver a whole press to the ViewPort/View that saw its `Press` and drop orphan events, so the OK press that launched your app never reaches you.

Conventions: buttons and menu actions fire on `Short`. Game movement uses `Press` + `Repeat`. `Long` is for secondary actions. **Back `Short` means back/exit**, and ViewDispatcher treats an unconsumed Back `Short` *or* `Long` as navigation. For logging, use `input_get_key_name(key)` and `input_get_type_name(type)`.

## 6. ViewDispatcher + SceneManager

A **View** draws and handles input for one screen. The **ViewDispatcher** owns a fullscreen ViewPort, a registry of Views keyed by `uint32_t` id, and a `FuriEventLoop` that runs on your thread. The **SceneManager** is a back-stack of scene ids, each with `on_enter`, `on_event` and `on_exit`. Scenes usually *share* module instances: `on_enter` configures a module and switches to it, and `on_exit` resets it.

### 6.1 Lifecycle (code in §10)
1. `furi_record_open(RECORD_GUI)`.
2. `view_dispatcher_alloc()`, **on the thread that will call `view_dispatcher_run`**. Its event loop is bound to the allocating thread and `furi_check`s it.
3. `scene_manager_alloc(&handlers, app)`.
4. Set the callbacks: `view_dispatcher_set_event_callback_context`, `..._set_custom_event_callback`, `..._set_navigation_event_callback`.
5. `view_dispatcher_attach_to_gui(vd, gui, ViewDispatcherTypeFullscreen)`, or `...Window` to keep the status bar.
6. `view_dispatcher_add_view(vd, id, x_get_view(x))` for every module or View. A duplicate id `furi_check`s; one View under two ids is fine.
7. `scene_manager_next_scene(sm, FirstScene)`.
8. `view_dispatcher_run(vd)`, which blocks until `view_dispatcher_stop()`.
9. `view_dispatcher_remove_view()` for **every** id.
10. `view_dispatcher_free` (also detaches from the GUI; `furi_check`s that no views remain) → `scene_manager_free` → module `_free`s → `furi_record_close`.

Two calls to avoid:
- `view_dispatcher_enable_queue()` is **deprecated and a no-op** (it only causes a `-Wdeprecated-declarations` warning). The queue is always on in all three firmwares, so delete the call from old code.
- `view_dispatcher_check_id()` returns true when the id is *free* in current firmware source, the opposite of its doc comment, and Momentum doesn't export it.

### 6.2 Scene tables: the X-macro pattern used by every official app

**`scenes/myapp_scene_config.h`** has one line per scene, `(prefix, name, Id)`:
```c
ADD_SCENE(myapp, menu, Menu)
ADD_SCENE(myapp, counter, Counter)
ADD_SCENE(myapp, about, About)
```
**`scenes/myapp_scene.h`** (the config file has no include guard on purpose):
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
**`scenes/myapp_scene.c`**:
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
Each scene then lives in `scenes/myapp_scene_<name>.c` and defines its three handlers. ufbt compiles every `.c` under the app folder, subfolders included.

### 6.3 Event flow and navigation

- **Custom event:** a module callback calls `view_dispatcher_send_custom_event(vd, id)`. The event is queued, then on the dispatcher thread the current View's custom callback sees it first. If not consumed, your custom-event callback calls `scene_manager_handle_custom_event(sm, id)`, and the current scene's `on_event` receives `{SceneManagerEventTypeCustom, id}`.
- **Back:** the View's input callback returns false. If the View has a previous callback, the dispatcher switches to the id it returns. Otherwise your navigation callback calls `scene_manager_handle_back_event(sm)`, which delivers `on_event({SceneManagerEventTypeBack})`. If that returns false, the manager pops: `on_exit` of the current scene, then `on_enter` of the previous. On the **first** scene the pop runs `on_exit` and returns false, your callback returns false, the dispatcher stops, and the app exits.

**Why route actions through custom events** instead of switching scenes inside module callbacks:
- All navigation stays in `on_event`.
- The switch waits until the module has finished processing the key. Some modules call you while holding their model lock (variable_item_list's enter callback, for example), and your `on_exit` is about to reset that very module.

| Call | Effect |
|---|---|
| `scene_manager_next_scene(sm,id)` | `on_exit(cur)`, push `id`, `on_enter(id)` |
| `scene_manager_previous_scene(sm)` | Pop the current scene, `on_exit` it, `on_enter` the previous. Returns false if nothing remains |
| `scene_manager_search_and_switch_to_previous_scene(sm,id)` | Pop back to an earlier `id`, discarding the scenes in between |
| `..._search_and_switch_to_previous_scene_one_of(sm,ids,n)` | Same, for the first match |
| `scene_manager_search_and_switch_to_another_scene(sm,id)` | Keep only the first scene, then push `id` |
| `scene_manager_has_previous_scene(sm,id)`, `scene_manager_get_current_scene(sm)` | Queries |
| `scene_manager_set_scene_state(sm,id,u32)` / `get_scene_state` | One `uint32_t` per scene that survives exit/enter; typically the menu cursor |
| `scene_manager_stop(sm)` | Runs the current scene's `on_exit` without popping it. To quit from code: `scene_manager_stop(sm); view_dispatcher_stop(vd);` |

`view_dispatcher_switch_to_view(vd, VIEW_NONE)` also stops the dispatcher.

### 6.4 Ticks, timers, background threads

- **Tick:** `view_dispatcher_set_tick_event_callback(vd, cb, period_ms)`, with `cb` calling `scene_manager_handle_tick_event(sm)`, delivers `SceneManagerEventTypeTick` to the current scene. It is a low-priority idle tick that is skipped while the loop is busy, so it is not regular. It needs a dispatcher-owned loop (`view_dispatcher_alloc`, not `_alloc_ex`).
- **Regular timing:** attach a timer to the dispatcher's loop. Its callback runs on the dispatcher thread, so it may touch views and models. Compiled:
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
- Never call `furi_event_loop_run()` on that loop yourself; `view_dispatcher_run()` already does.
- **Worker threads:** reach the UI only via `view_dispatcher_send_custom_event()`, which is thread-safe. It blocks while the 16-entry queue is full, so never flood it from the dispatcher thread itself: nothing would be left to drain it.

## 7. Custom View with a model

This is `views/counter_view.c` from the skeleton: Left/Right change a number and OK calls back into the scene. Pattern from `applications/main/gpio/views/gpio_test.c`.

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
- **Different callbacks get different pointers.** The draw callback receives the **model**. Input, enter, exit and custom callbacks receive the **context** set with `view_set_context()`. Mixing them up compiles fine and crashes at runtime.
- **Model type.** `ViewModelTypeLocking` guards the model with a recursive mutex; you need it because draw runs on the GUI thread while input runs on yours. Use `ViewModelTypeLockFree` only when torn reads are harmless. You can allocate a model only once per View; it starts zeroed.
- **`with_view_model(view, Type * name, { code }, update)`** locks the model, runs the block, unlocks, and redraws if `update` is true (a runtime bool works). It is a plain macro, so **never `return`, `break` or `goto` out of the block**: the unlock is skipped, and the next redraw blocks the GUI thread forever.
- **Input return value.** Return `true` when you consume the event and `false` for keys you don't handle, *especially Back*, so the dispatcher can navigate.
- **Enter/exit callbacks.** `view_set_enter_callback` / `view_set_exit_callback` start and stop per-view timers or animations. `view_tie_icon_animation(view, anim)` makes an `IconAnimation` redraw the View on each frame.
- **Previous callback.** `view_set_previous_callback(view, cb)` returns the view id to go back to, for navigation without scenes. `VIEW_NONE` exits; `VIEW_IGNORE`, the default when unset, defers to the navigation callback. Leave it unset when you use SceneManager.
- **Freeing.** `view_free()` frees the model too. Remove the View from the dispatcher before freeing it.

## 8. Stock modules

All modules are in `<gui/modules/*.h>` and exported in all three SDKs. They share one pattern: `x_alloc()`, `x_get_view()`, configure, `x_reset()` in `on_exit`, `x_free()`. The **Strings** column says whether the module copies strings you pass or keeps your pointer. "**ptr**" means it reads your pointer on every redraw, so a stack buffer that goes out of scope draws garbage or crashes; use literals, app-struct fields or a `FuriString` that outlives the screen.

| Module | Purpose | Key calls | Strings |
|---|---|---|---|
| `submenu` | Text menu | `submenu_add_item(m,label,index,cb(ctx,index),ctx)`, `_set_header`, `_set_selected_item`, `_get_selected_item`, `_change_item_label`, `_add_item_ex` (callback gets every `InputType`) | copied |
| `variable_item_list` | Settings rows `< value >` | `variable_item_list_add(l,label,count,change_cb,ctx)`→`VariableItem*`, `variable_item_set_current_value_index/_text`, `variable_item_get_context`, `variable_item_list_set_enter_callback` (callback must be non-NULL) | label **ptr**, value copied |
| `widget` | Composed static screen | `widget_add_string_element`, `_string_multiline_`, `_text_box_`, `_text_scroll_`, `_button_`, `_icon_`, `_rect_`, `_circle_`, `_line_element`; `widget_reset` | copied |
| `dialog_ex` | Header, text, icon, up to 3 soft keys | `dialog_ex_set_header/_text/_icon`, `_set_left/center/right_button_text`, `_set_result_callback(cb(DialogExResult,ctx))`, `_set_context` | copied |
| `popup` | Message, optional auto-dismiss | `popup_set_header/_text/_icon`, `_set_callback`, `_set_context`, `_set_timeout(ms)`, `_enable_timeout` | **ptr** |
| `text_input` | Keyboard | `text_input_set_result_callback(t,cb,ctx,buf,size,clear_default)`, `_set_header_text`, `_set_validator`, `_set_minimum_length` | header **ptr**; edits *your* `buf` in place |
| `byte_input` | Hex bytes | `byte_input_set_result_callback(b,done_cb,changed_cb,ctx,bytes,count)`, `_set_header_text` | header **ptr**; edits `bytes` in place |
| `number_input` | Integer | `number_input_set_result_callback(n,cb(ctx,int32_t),ctx,cur,min,max)`, `_set_header_text` | copied |
| `date_time_input` | `DateTime` | `date_time_input_set_result_callback(d,changed_cb,done_cb,ctx,DateTime*)`, `_set_editable_fields(dti,year,month,day,hour,min,sec)` (6 bools) | edits your struct |
| `text_box` | Scrollable read-only text | `text_box_set_text`, `_set_font(TextBoxFontText/Hex)`, `_set_focus(TextBoxFocusStart/End)` | **ptr** |
| `loading` | Hourglass | alloc/get_view/free only | swallows *all* keys, Back included |
| `menu` / `button_menu` / `button_panel` | Icon menu / button grid / icon matrix | `menu_add_item(m,label,icon,index,cb,ctx)`; `button_menu_add_item(m,label,index,cb,type,ctx)`; `button_panel_reserve/_add_item` | |
| `file_browser` | Embedded browser | `file_browser_alloc(FuriString* result)`, `_configure`, `_start`, `_set_callback`; usually `dialog_file_browser_show()` is simpler | |
| `empty_screen` | Blank View | alloc/get_view/free | |

Submenu and widget appear in the skeleton (§10). The snippets below are scene code compiled against the skeleton's `MyApp`, extended with `VariableItemList* var_list; TextInput* text_input; Popup* popup; uint8_t level; char name[24];` plus matching view ids and events.

**variable_item_list:** one option row and one action row.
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

**text_input:** the keyboard writes into your buffer *while the user types*, so after Back the partial edit stays. If you need cancel semantics, edit a scratch copy and commit it in the result callback. The result callback fires on Save once the minimum length is reached. `clear_default_text = true` makes the first keypress replace the pre-filled text. Maximum length is `size - 1`.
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

**popup with timeout:** the timer starts when the view is *entered*, so configure the popup before `switch_to_view`. `popup_reset()` clears the callback and the timeout, so set both on every enter. The callback runs on the **timer thread** on timeout, and on the input path for any short keypress, so it should only post an event.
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

**Callbacks that see every input type:** a widget button's `ButtonCallback(GuiButtonType, InputType, ctx)` fires for **every** input type of its key (Press, Short, Release, Long, Repeat). Without a filter on `InputTypeShort`, the action runs two or three times. The same is true of `submenu_add_item_ex` and `button_menu`. `dialog_ex` reports Press/Release only after `dialog_ex_enable_extended_events()`.

**ViewHolder** (one View, no dispatcher; `applications/examples/example_view_holder/`). Sequence:
1. `view_holder_alloc()`
2. `view_holder_attach_to_gui(vh, gui)` (fullscreen)
3. `view_holder_set_view(vh, view)`
4. `view_holder_set_back_callback(vh, cb, ctx)`. It fires on an unconsumed Back Short.
5. Block your thread, e.g. on a `FuriApiLock` or a queue.
6. `view_holder_set_view(vh, NULL)`
7. `view_holder_free(vh)`, which `furi_check`s that the view is NULL. Then free the module.

Under ViewHolder, View input callbacks run on the GUI thread. Never call `view_holder_set_view` from one: it busy-waits for the key to be released.

## 9. Icons and images

- **Image assets.** Set `fap_icon_assets="images"` in `application.fam` (the ufbt template already does). Every `images/<name>.png` becomes `const Icon I_<name>` (dashes become underscores) in the generated `<appid>_icons.h`. Example: `#include "myapp_icons.h"`, then `canvas_draw_icon(canvas, x, y, &I_heart_8x8);` for `images/heart_8x8.png`.
- **Format.** Draw icons in pure black and white. The converter (`scripts/flipper/assets/icon.py`) does PIL `convert("1")`, so color and gray get dithered. **Alpha is ignored**: a transparent pixel takes its underlying RGB value, which is often black, so flatten onto white. Black pixels are drawn. White pixels clear what's underneath unless `canvas_set_bitmap_mode(c, true)` is on.
- **Animations.** Make a folder `images/<name>/` holding a text file `frame_rate` (frames per second, e.g. `4`) plus same-size frames `frame_00.png, frame_01.png, …` (sorted by name). This yields `const Icon A_<name>`. Play it with `icon_animation_alloc(&A_name)` → `icon_animation_set_update_callback(a, cb, ctx)` → `icon_animation_start(a)`, and draw with `canvas_draw_icon_animation`. The update callback runs on the timer thread, so just call `view_port_update` there. In a View, use `view_tie_icon_animation(view, a)` instead and start/stop the animation in enter/exit. `canvas_draw_icon(&A_x)` draws only frame 0. To free: `icon_animation_stop` + `icon_animation_free`.
- **App icon.** `fap_icon="myapp.png"` must be exactly **10x10** and at most 32 bytes compressed, or the build fails.
- **Firmware icons.** Official firmware and Unleashed export **no** built-in icons (no `I_*` symbols in `api_symbols.csv`), so ship your own PNGs. Momentum exports about 264 (§11).

## 10. Complete skeleton

Flow: submenu → Counter (the custom View from §7) or About (widget) → Back returns; Back on the menu exits. The scene table files are in §6.2 and the view in §7. Compiled unchanged with ufbt against official 1.5.1, Momentum mntm-012 and Unleashed unlshd-095.

```
myapp/  application.fam  myapp.png(10x10)  images/  myapp.h  myapp.c
        scenes/myapp_scene_config.h  myapp_scene.h  myapp_scene.c        (§6.2)
        scenes/myapp_scene_menu.c  myapp_scene_counter.c  myapp_scene_about.c
        views/counter_view.h  counter_view.c                             (§7)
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

To add a scene: add a line to `myapp_scene_config.h`, create `scenes/myapp_scene_<name>.c` with its three handlers, add a view id with its `add_view`/`remove_view` pair, and add any new event ids.

## 11. Variant notes (Momentum / Unleashed)

These notes come from diffing the `+` rows of `targets/f7/api_symbols.csv` and the SDK headers of official 1.5.1 (API 88.2), Momentum mntm-012 (API 87.1) and Unleashed unlshd-095 (API 88.26). Every call used in the code above exists with the same signature in all three.

For per-firmware builds, API-version mismatches and the `FW_ORIGIN_Official/Momentum/Unleashed` guard macros, see `firmware-variants.md`.

**Momentum lacks** `canvas_get_buffer`, `canvas_get_buffer_size`, `gui_view_port_send_to_back` and `view_dispatcher_check_id`. Its `widget_add_text_box_element()` returns `WidgetElement*` instead of `void`; calling it as a statement is portable.

**Momentum-only GUI additions:**
- Canvas and elements: `canvas_current_font_width`, `canvas_draw_icon_animation_ex` (scaled), `canvas_draw_overlay`, `elements_scrollbar_horizontal`, `elements_scrollable_text_line_centered`
- Submenu: `submenu_add_lockable_item`, `submenu_remove_item`, `submenu_set_orientation`
- Variable item list: `variable_item_list_get`, `variable_item_list_set_header`, `variable_item_set_locked`
- Other modules: `menu_get_selected_item`, `text_input_show_illegal_symbols`, `file_browser_set_select_right`
- GUI: `gui_set_hide_statusbar`, `gui_set_lockdown_inhibit`, `gui_is_lockdown`
- ASCII keyboard events: `AsciiEvent`, `view_port_ascii_callback_set`, `view_set_ascii_callback`
- About 264 firmware icons (`I_ButtonCenter_7x7`, `I_Ok_btn_9x9`, `I_back_10px`, `A_Loading_24`, …). Using any of them breaks the official build.

**Unleashed-only GUI additions** (Unleashed is a strict superset of official):
- `view_dispatcher_show_loading(vd)`: a built-in spinner until the next view switch. It swallows all keys.
- Loading: `loading_set_text`, `loading_set_progress`, `loading_reset_progress`
- Canvas: `canvas_set/get_orientation`, `canvas_current_font_width`, `canvas_draw_icon_bitmap`, `elements_scrollable_text_line_str`
- Submenu and lists: `submenu_add_lockable_item`, `submenu_remove_item`, `submenu_set_orientation`, `variable_item_list_get`, `variable_item_set_locked`
- Other: `menu_set_style`, `button_panel_reset_selection`, `gui_set_lockdown_inhibit`, `gui_is_lockdown`

**Both forks:**
- The `Font` enum gains `FontBatteryPercent` *after* `FontBigNumbers`, so the four standard values are unchanged.
- The ViewDispatcher queue and event-loop model, including the `enable_queue` deprecation, matches official.
- `submenu_remove_item` is also in official *dev* (API 88.5), but not in release 1.5.1.

## 12. Gotcha checklist

| Symptom | Cause / fix |
|---|---|
| Whole device freezes | Blocking or slow work (`furi_delay_ms`, file I/O, full queue) in a ViewPort draw/input callback on the GUI thread. Queue the event and work in your loop |
| Freeze after a key press in a custom View | `return`/`break` inside a `with_view_model` block left the model locked |
| `furi_check` crash on exit | One of: a View still registered at `view_dispatcher_free()`; `view_port_free()` before `gui_remove_view_port()`; `view_holder_free()` with a view still set; an event-loop timer not freed before `view_dispatcher_free()` |
| `furi_crash` in draw | Wrong `Align` axis in `canvas_draw_str_aligned` |
| Text invisible or clipped at the top | `canvas_draw_str` takes a baseline y; use `AlignTop` or y ≥ font height |
| Garbage text, or a crash once a function returns | Stack buffer passed to `popup_set_*`, `text_box_set_text`, `text_input_set_header_text`, `byte_input_set_header_text` or a `variable_item_list_add` label (all stored by pointer) |
| Action runs 2–3 times per press | Widget button / `submenu_add_item_ex` / `button_menu` callback not filtered on `InputTypeShort` |
| Nothing happens on a long press | Only `Short` handled; a hold yields `Long`/`Repeat`, never `Short` |
| Back does nothing in a custom View | The input callback returns `true` for Back |
| Popup never closes | Timeout set after `switch_to_view`, wiped by `popup_reset()`, or `popup_enable_timeout()` missing |
| Settings row shows an empty value | `variable_item_set_current_value_text()` never called after `variable_item_list_add` |
| Big numbers blank | `FontBigNumbers` has digits/punctuation only |
| Image draws as a black blob | Transparent PNG: alpha is ignored, so flatten onto white |
| `ViewPort lockup` in the log | `view_port_update()` called while holding a mutex the draw callback waits on |
| `view_dispatcher_enable_queue` deprecation warning | Delete the call |
| Builds on official, fails on Momentum (or vice versa) | Variant-only symbol (§11); guard it with `FW_ORIGIN_*` |
