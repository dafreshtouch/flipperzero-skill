# Furi core API for apps

What's here: the Furi kernel layer every `.fap` uses (records, memory, checks, logging, time, FuriString, threads, sync primitives, timers, FuriEventLoop) plus two compile-verified main-loop skeletons.
Read it when writing or reviewing app C code that does more than draw one dialog, and whenever a crash smells like threading, lifetime or teardown order.

All code blocks marked *compiled* were built with ufbt against official SDK 1.5.1 (API 88.2), Momentum mntm-012 (87.1) and Unleashed unlshd-095 (88.26). Runtime behavior was not tested on hardware.

## Contents

1. [Ground rules](#ground-rules) - threads, ticks, ISR, `-Werror` format traps
2. [Records](#records)
3. [Memory](#memory)
4. [Checks and crashes](#checks-and-crashes)
5. [Logging](#logging)
6. [Time and delays](#time-and-delays)
7. [FuriString](#furistring)
8. [Threads](#threads)
9. [Sync primitives](#sync-primitives)
10. [FuriTimer](#furitimer)
11. [FuriEventLoop](#furieventloop)
12. [Recommended main loop (ViewPort + queue)](#recommended-main-loop-viewport--queue)
13. [Event-loop variant and ViewDispatcher integration](#event-loop-variant-and-viewdispatcher-integration)
14. [Teardown order cheat-sheet](#teardown-order-cheat-sheet)
15. [Random numbers](#random-numbers)
16. [Variant notes (Momentum / Unleashed)](#variant-notes-momentum--unleashed)

## Ground rules

- `#include <furi.h>` pulls in all of `furi/core/*` (thread, mutex, queue, timer, event loop, string, log, check, memmgr, record, pubsub, stream buffer).
- **Your code runs in several threads even if you create none.** The app entry point runs in the app thread (stack = `stack_size` in `application.fam`). ViewPort draw/input callbacks run in the **GUI service thread**. `FuriTimer` callbacks run in the **FreeRTOS timer service thread**. A thread-signal callback runs in the **sender's** thread. Anything shared with those callbacks needs a mutex or must be passed through a queue.
- **Timeouts are in kernel ticks.** The tick is 1 kHz on current firmware, so ms == ticks, but write `furi_ms_to_ticks(ms)` for clarity. `FuriWaitForever` blocks indefinitely; `0` means try once.
- **Only symbols marked `+` in `targets/f7/api_symbols.csv` are callable.** Some functions are declared in public headers but disabled (e.g. `storage_dir_rewind`, `furi_thread_alloc_service`): the code compiles, then ufbt's APPCHK step fails with `Symbols not resolved ... in API, but disabled`.
- **Builds use `-Werror`**, so format strings must be exact: `uint32_t` is `long unsigned int` on arm-none-eabi, so use `%lu` (or `PRIu32`), `int32_t` uses `%ld`, `size_t` uses `%zu`. Floats must be cast: `(double)f`, because `-Werror=double-promotion` rejects implicit promotion. Both errors were reproduced with ufbt.
- **ISR context** (furi_hal interrupt callbacks: GPIO, serial RX, etc.):

| Call from ISR | OK? |
|---|---|
| `furi_message_queue_put/get(..., 0)` | yes, timeout **must** be 0 (otherwise returns `FuriStatusErrorParameter`) |
| `furi_semaphore_release`, `furi_semaphore_acquire(..., 0)` | yes |
| `furi_event_flag_set`, `furi_thread_flags_set`, `furi_event_loop_stop` | yes |
| `furi_mutex_*` | no, returns `FuriStatusErrorISR` |
| `furi_event_flag_wait`, any `*_alloc`/`*_free`, `malloc`/`free` | no, `furi_check` crash (`malloc` crashes with "memmgt in ISR") |
| `FURI_LOG_*`, storage, GUI | no |

## Records

Services publish singletons ("records") by name. `furi_record_open(name)` returns the service pointer; `furi_record_close(name)` releases it.

| Macro | Header | Returns |
|---|---|---|
| `RECORD_GUI` | `<gui/gui.h>` | `Gui*` |
| `RECORD_STORAGE` | `<storage/storage.h>` | `Storage*` |
| `RECORD_DIALOGS` | `<dialogs/dialogs.h>` | `DialogsApp*` |
| `RECORD_NOTIFICATION` | `<notification/notification_messages.h>` | `NotificationApp*` |
| `RECORD_INPUT_EVENTS` | `<input/input.h>` | `FuriPubSub*` (raw input events) |
| `RECORD_LOADER` | `<loader/loader.h>` | `Loader*` |
| `RECORD_POWER` | `<power/power_service/power.h>` | `Power*` |
| `RECORD_BT` | `<bt/bt_service/bt.h>` | `Bt*` |
| `RECORD_DOLPHIN` | `<dolphin/dolphin.h>` | `Dolphin*` |
| `RECORD_EXPANSION` | `<expansion/expansion.h>` | `Expansion*` |

Rules and why:
- **Pair every open with exactly one close, by the same name, from the same thread** (contract in `furi/core/record.h`). Each open increments a holder count. A service whose record still has holders can never be destroyed. Closing a name that was never opened or created hits `furi_check` and crashes.
- `furi_record_open` **blocks until the record exists**. It never returns NULL. A misspelled name hangs the app forever with no error, so always use the macros.
- Open/close is cheap (a mutex plus an event flag). Common styles: open once in `app_alloc` and close in `app_free`, or open/close locally inside a helper such as `settings_save()`.
- The pointer stays valid until you close. Don't use it after closing.

## Memory

- `malloc/calloc/realloc/strdup` go to the FreeRTOS heap (`furi/core/memmgr.c`, `memmgr_heap.c`).
- **`malloc` never returns NULL.** On OOM it crashes with `furi_check(..., "out of memory")`. NULL checks are dead code. To avoid crashing on large buffers, check first with `memmgr_heap_get_max_free_block()` (largest contiguous block) and fail gracefully.
- **`malloc(0)` also crashes** (message "malloc(0)"). Guard computed sizes.
- **Returned memory is zeroed** (`pvPortMalloc` memsets the block), so `malloc` behaves like `calloc`.
- `realloc` always allocates new memory, copies and frees the old block. It never grows in place, so it fragments the heap. Size buffers up front.
- Heap inspection: `memmgr_get_free_heap()`, `memmgr_get_minimum_free_heap()`, `memmgr_heap_get_max_free_block()`. CLI: `free`, `free_blocks`, `top`. On app exit the loader logs `Application stopped. Free heap: N`. Compare that number across runs to spot leaks.
- A FAP's code and data are loaded into this same heap, and so are thread stacks. Big apps leave less free heap.
- `aligned_malloc`/`aligned_free` must be used as a pair.

## Checks and crashes

`furi/core/check.h`, `documentation/FuriCheck.md`.

| Macro | Behavior |
|---|---|
| `furi_check(cond)` / `furi_check(cond, "msg")` | Always evaluated. On failure: crash, which logs, stores the info and reboots. |
| `furi_assert(cond[, "msg"])` | **Compiled out in ufbt builds.** All three SDKs pass `-DFURI_NDEBUG` (verified in `sdk.opts`). Never put side effects in it. Use `furi_check` for anything that must hold. |
| `furi_crash("msg")` | Unconditional crash. |
| `furi_halt("msg")` | Stops the system without rebooting. Apps rarely need it. |

Pass a string literal as the message. Only messages stored in flash survive the reboot and get displayed afterwards. Most Furi APIs `furi_check` their arguments (NULL pointers, wrong thread, wrong state), so misuse usually produces an immediate "furi_check failed" crash instead of silent corruption.

## Logging

```c
#define TAG "MyApp"                              // one tag per module
FURI_LOG_E(TAG, "open failed: %s", err);         // Error
FURI_LOG_W(TAG, "retry %lu", n);                 // Warn
FURI_LOG_I(TAG, "started");                      // Info (default visible level)
FURI_LOG_D(TAG, "state=%d", (int)s);             // Debug
FURI_LOG_T(TAG, "raw %02X", b);                  // Trace
```
- No trailing `\n`: the logger adds the timestamp, level, tag and newline. `FURI_LOG_RAW_x(fmt, ...)` prints without the prefix.
- The default level is **Info**, so D and T messages are dropped unless you raise the level.
- **Viewing logs:** `ufbt cli` (or any serial terminal on the Flipper's USB CDC port), then `log` (current level) or `log debug` / `log trace`. A level given to `log` applies only to that session and is restored on Ctrl+C. Valid levels: `none error warn info debug trace default`. For a persistent setting use Settings → System → Log Level. The `log` command is the same in Momentum and Unleashed.
- `printf()`/`puts()` in an app thread with no stdout redirect go **raw to the log output**, line-buffered and without level filtering. Prefer `FURI_LOG_*`.
- Logging takes a mutex and formats text. Don't log from ISRs. Avoid heavy logging in draw callbacks.

## Time and delays

| Function | Notes |
|---|---|
| `furi_get_tick()` | `uint32_t` ticks since boot. Wraps after about 49.7 days at 1 kHz, so compare with unsigned subtraction (`now - start >= dt`). |
| `furi_ms_to_ticks(ms)`, `furi_kernel_get_tick_frequency()` | conversion and tick rate |
| `furi_delay_ms(ms)` | Sleeps the thread. Adds 1 tick so it waits *at least* `ms`. `furi_delay_ms(0)` yields. |
| `furi_delay_tick(t)`, `furi_delay_until_tick(t)` | tick-based sleeps |
| `furi_delay_us(us)` | **Busy-wait** (DWT counter). Only for short hardware timing. |

Never sleep in a draw/input callback, a timer callback or an event-loop callback: that stalls the GUI, every system timer, or your whole loop respectively.

## FuriString

Heap string (`furi/core/string.h`, M*LIB-backed). Always `furi_string_alloc*()` → use → `furi_string_free()`.

```c
FuriString* s = furi_string_alloc();               // or _alloc_set_str("x"), _alloc_printf(fmt, ...)
furi_string_printf(s, "%s-%lu", "id", (uint32_t)42); // replaces content
furi_string_cat_printf(s, " %.2f", (double)1.5f);  // appends
furi_string_cat(s, "!");                           // macro: FuriString* or const char*
if(furi_string_search_char(s, '!') != FURI_STRING_FAILURE) { /* found */ }
FURI_LOG_I(TAG, "%s (%zu)", furi_string_get_cstr(s), furi_string_size(s));
furi_string_free(s);
```
- `furi_string_get_cstr()` returns a pointer into the string. It is invalidated by any later modification or free.
- `furi_string_set`, `_cat`, `_cmp`, `_equal`, `_start_with`, `_end_with`, `_replace_all`, `_search` are `_Generic` macros that accept a `FuriString*` or a C string.
- Others: `furi_string_reset` (empty it, keep the buffer), `_trim` (default `" \n\r\t"`), `_left/_right/_mid`, `_replace_at`, `_equal`, `_cmpi`, `_utf8_*`.
- Many APIs (FlipperFormat, path helpers, file browser) take a caller-allocated `FuriString*` as an out-parameter. Allocate it before the call and free it yourself.

## Threads

```c
FuriThread* t = furi_thread_alloc_ex("MyWorker", 1024 /*stack bytes*/, worker_body, ctx);
furi_thread_set_priority(t, FuriThreadPriorityLow);   // setters only while Stopped
furi_thread_start(t);
...                                                    // tell it to stop (flag, queue, signal)
furi_thread_join(t);                                   // waits for worker_body to return
int32_t rc = furi_thread_get_return_code(t);
furi_thread_free(t);                                   // only after join
```
- Signature: `int32_t worker_body(void* ctx)`. The thread ends when the function returns. There is no kill. Design a stop request and **always join before free**: freeing a running thread `furi_check`-crashes.
- Stack must be a multiple of 4, at most 256 KiB. Typical workers use 1–2 KiB; FlipperFormat/storage-heavy code wants 2–4 KiB. When a thread exits with less than 256 B of stack left, the system logs "Stack watermark is too low" (debug firmware crashes instead). Check live with `furi_thread_get_stack_space(furi_thread_get_current_id())`.
- Priorities: `FuriThreadPriorityLow/Normal(default)/High/Highest`. Raising priority starves the GUI. Leave it at Normal unless you have measured a problem.
- Child threads inherit the parent's **appid**, which is what makes `APP_DATA_PATH()` resolve correctly inside workers. Timer-service and GUI threads do *not* carry your appid (see storage-and-data.md).
- Don't `join` a thread from inside a callback that it is waiting on (deadlock). `join` busy-polls with 2-tick sleeps until the thread is fully stopped.
- **Thread flags** are a lightweight per-thread notification: `furi_thread_flags_set(furi_thread_get_id(t), bits)` (ISR-safe) and `furi_thread_flags_wait(bits, FuriFlagWaitAny, timeout)` in the target thread. Bits 0–30 only. The return value has bit 31 set on error (`FuriFlagErrorTimeout`, etc.), so test `ret & FuriFlagError` first.
- **Signals:** `furi_thread_signal(thread, FuriSignalExit, NULL)` calls the target's signal callback **in the caller's thread**. `loader close` (CLI) sends `FuriSignalExit` to the running app. `furi_event_loop_run()` (and therefore `view_dispatcher_run()`) installs a default handler that stops the loop. Classic loops must install their own (see the main-loop example).

## Sync primitives

| Primitive | Alloc / free | Use | Gotchas |
|---|---|---|---|
| `FuriMutex` | `furi_mutex_alloc(FuriMutexTypeNormal \| FuriMutexTypeRecursive)` / `_free` | `furi_mutex_acquire(m, FuriWaitForever)` / `_release(m)` | Release from the owner thread. Not in ISR. Don't call `view_port_update()` while holding a mutex that your draw callback also takes. ViewPort logs "ViewPort lockup" when that happens. |
| `FuriMessageQueue` | `furi_message_queue_alloc(count, item_size)` / `_free` | `put(q, &item, timeout)`, `get(q, &item, timeout)` | Copies `item_size` bytes by value. A `put` with timeout 0 into a full queue returns `FuriStatusErrorResource`, so the event is **dropped**. |
| `FuriSemaphore` | `furi_semaphore_alloc(max, initial)` / `_free` | `acquire(s, timeout)`, `release(s)` | counting semaphore |
| `FuriEventFlag` | `furi_event_flag_alloc()` / `_free` | `set(f, bits)`, `wait(f, bits, FuriFlagWaitAny\|FuriFlagWaitAll [\|FuriFlagNoClear], timeout)` | **Bits 0–23 only**; higher bits crash. `wait` returns flags or an error code with bit 31 set. |
| `FuriStreamBuffer` | `furi_stream_buffer_alloc(size, trigger_level)` / `_free` | `send(sb, data, len, timeout)`, `receive(...)` | Single writer and single reader only. Good for ISR → thread byte streams. |
| `FuriPubSub` | `furi_pubsub_alloc` / `_free` | `subscribe(ps, cb, ctx)` → `FuriPubSubSubscription*`, `unsubscribe`, `publish` | Callbacks run synchronously in the publisher's thread while it holds the pubsub mutex. Keep them tiny, and don't publish or unsubscribe from inside one. Always unsubscribe before your context dies. |

All `*_free` calls `furi_check` that nobody is still using the object. Freeing a queue, mutex, semaphore, event flag or stream buffer **that is still subscribed to a FuriEventLoop crashes**, so unsubscribe first.

## FuriTimer

```c
FuriTimer* timer = furi_timer_alloc(cb, FuriTimerTypePeriodic /* or Once */, ctx);
furi_timer_start(timer, furi_ms_to_ticks(500));  // also restarts with a new period
furi_timer_stop(timer);
furi_timer_free(timer);                          // flushes the timer queue; callback is done after this
```
The callback `void cb(void* ctx)` runs in the **single, shared FreeRTOS timer service thread**. Consequences:
- **Never block or do slow work** (no storage, no `FuriWaitForever` puts, no long loops). Every timer in the system waits behind you. Forward an event with `furi_message_queue_put(q, &ev, 0)` and return.
- **Data touched by the callback needs a mutex**, or should only be touched by the callback indirectly via the queue.
- **Never `furi_timer_free()` a timer from its own callback** (or from any timer callback). `free` waits for the timer thread, so it deadlocks. Stop and free from your app thread, and free the timer **before** freeing anything its callback touches (the queue in the example below).
- `APP_DATA_PATH()` resolved in the timer thread points at the wrong folder (`/ext/apps_data/system`). Do file I/O in the app thread.
- `furi_timer_start/stop` are asynchronous commands to the timer thread. `furi_timer_is_running()` may return stale state.

If you use a FuriEventLoop, prefer `FuriEventLoopTimer` (next section): its callback runs in your loop thread, so none of the above applies.

## FuriEventLoop

`furi/core/event_loop.h`, `event_loop_timer.h`; examples in `applications/examples/example_event_loop/` (timer, mutex, stream buffer, event flags, multi-thread).

An epoll-style dispatcher: you subscribe primitives and timers, then `furi_event_loop_run()` calls your callbacks **in the loop's thread** until `furi_event_loop_stop()`.

**Is it the recommended pattern?** The docs don't mandate it, and many firmware apps still use the classic `furi_message_queue_get` loop. But `ViewDispatcher` is built on it: its queue is always on, `view_dispatcher_enable_queue()` is deprecated, and `view_dispatcher_get_event_loop()` exposes the loop. So any ViewDispatcher/SceneManager app already runs one, and should attach extra queues and timers to that loop instead of spawning timer threads. For a single-ViewPort app either pattern is fine. Pick the event loop when you have several event sources.

API:
- `furi_event_loop_alloc()` binds the loop **to the calling thread**. Every `furi_event_loop_*` call except `stop` must come from that thread (checked, crash otherwise). There can be one loop per thread.
- `furi_event_loop_subscribe_message_queue / _semaphore / _mutex / _event_flag / _stream_buffer(loop, obj, event, cb, ctx)`. Callback: `void cb(FuriEventLoopObject* obj, void* ctx)`.
  - `event` is `FuriEventLoopEventIn` (data available / released) or `FuriEventLoopEventOut` (space available / acquired). You can OR in `FuriEventLoopEventFlagEdge` (fire on change only) and `FuriEventLoopEventFlagOnce` (auto-unsubscribe after the first event).
  - **Default is level-triggered.** If your callback doesn't drain the queue (e.g. one `furi_message_queue_get(q, &x, 0)` per item), it is called again immediately. Never use blocking timeouts on a subscribed object inside callbacks.
  - An object can be subscribed only once per loop: a second subscribe in the same loop crashes, even for the other direction. Two different loops may take `In` and `Out` of the same object, as `example_event_loop_multi.c` does with a stream buffer.
- `furi_event_loop_unsubscribe(loop, obj)` must happen before freeing `obj` and before `furi_event_loop_free`. `furi_event_loop_is_subscribed()` and `furi_event_loop_maybe_unsubscribe()` (inline) are available.
- Timers: `furi_event_loop_timer_alloc(loop, cb, FuriEventLoopTimerTypePeriodic|Once, ctx)`, `_start(t, ticks)`, `_restart`, `_stop`, `_is_running`, `_get_remaining_time`, `_free`. You may start, stop or free timers from inside a timer callback. **Free all timers before `furi_event_loop_free()`.**
- `furi_event_loop_tick_set(loop, interval, cb, ctx)` is a low-priority idle tick that may be skipped when the loop is busy. Don't use it on a ViewDispatcher's loop: `view_dispatcher_run` overwrites it. Use `view_dispatcher_set_tick_event_callback` or a loop timer there.
- `furi_event_loop_pend_callback(loop, cb, ctx)` defers a call, but only from the loop thread itself. For cross-thread work, post to a subscribed queue.
- `furi_event_loop_stop(loop)` is callable from any thread or ISR.
- `furi_event_loop_subscribe_thread_flags(loop, cb, ctx)` dispatches `furi_thread_flags_set()` on the loop thread. Unsubscribe with `_unsubscribe_thread_flags` before freeing the loop.

## Recommended main loop (ViewPort + queue)

*compiled.* Classic pattern: callbacks only forward events. All state changes happen in the app thread. The draw callback reads state under a mutex.

```c
#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>
#define TAG "MyApp"

typedef enum { AppEventTypeKey, AppEventTypeTick, AppEventTypeExit } AppEventType;
typedef struct { AppEventType type; InputEvent input; } AppEvent;

typedef struct {
    Gui* gui;
    ViewPort* view_port;
    FuriMessageQueue* queue;
    FuriTimer* timer;
    FuriMutex* mutex; // guards counter/ticks: draw callback runs in the GUI thread
    uint32_t counter, ticks;
} App;

static void draw_callback(Canvas* canvas, void* ctx) { // GUI thread: short, no blocking I/O
    App* app = ctx;
    furi_check(furi_mutex_acquire(app->mutex, FuriWaitForever) == FuriStatusOk);
    uint32_t counter = app->counter, ticks = app->ticks;
    furi_mutex_release(app->mutex);
    char buf[32];
    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    snprintf(buf, sizeof(buf), "Count: %lu", counter);
    canvas_draw_str(canvas, 2, 12, buf);
    snprintf(buf, sizeof(buf), "Ticks: %lu", ticks);
    canvas_draw_str(canvas, 2, 26, buf);
}

static void input_callback(InputEvent* input_event, void* ctx) { // GUI thread: forward only
    App* app = ctx;
    AppEvent event = {.type = AppEventTypeKey, .input = *input_event};
    furi_message_queue_put(app->queue, &event, FuriWaitForever);
}

static void timer_callback(void* ctx) { // timer thread: forward only, never block
    App* app = ctx;
    AppEvent event = {.type = AppEventTypeTick};
    furi_message_queue_put(app->queue, &event, 0);
}

static bool signal_callback(uint32_t signal, void* arg, void* ctx) { // sender's thread
    UNUSED(arg);
    App* app = ctx;
    if(signal != FuriSignalExit) return false;
    AppEvent event = {.type = AppEventTypeExit};
    furi_message_queue_put(app->queue, &event, 0);
    return true;
}

int32_t my_app_main(void* p) {
    UNUSED(p);
    App* app = malloc(sizeof(App)); // zeroed, never NULL
    app->mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    app->queue = furi_message_queue_alloc(8, sizeof(AppEvent));
    app->timer = furi_timer_alloc(timer_callback, FuriTimerTypePeriodic, app);
    app->view_port = view_port_alloc();
    view_port_draw_callback_set(app->view_port, draw_callback, app);
    view_port_input_callback_set(app->view_port, input_callback, app);
    app->gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(app->gui, app->view_port, GuiLayerFullscreen);
    furi_thread_set_signal_callback(furi_thread_get_current(), signal_callback, app);
    furi_timer_start(app->timer, furi_ms_to_ticks(500));

    AppEvent event;
    for(bool running = true; running;) {
        if(furi_message_queue_get(app->queue, &event, FuriWaitForever) != FuriStatusOk) continue;
        furi_check(furi_mutex_acquire(app->mutex, FuriWaitForever) == FuriStatusOk);
        if(event.type == AppEventTypeKey && event.input.type == InputTypeShort) {
            if(event.input.key == InputKeyBack) running = false;
            if(event.input.key == InputKeyOk) app->counter++;
        } else if(event.type == AppEventTypeTick) {
            app->ticks++;
        } else if(event.type == AppEventTypeExit) {
            running = false;
        }
        furi_mutex_release(app->mutex);
        view_port_update(app->view_port); // AFTER releasing the mutex the draw callback uses
    }

    // Teardown: stop producers first, then free in reverse order of creation
    furi_thread_set_signal_callback(furi_thread_get_current(), NULL, NULL);
    furi_timer_stop(app->timer);
    furi_timer_free(app->timer);                 // before the queue it writes to
    view_port_enabled_set(app->view_port, false);
    gui_remove_view_port(app->gui, app->view_port); // no more draw/input callbacks after this
    view_port_free(app->view_port);              // crashes if still attached to the GUI
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    furi_mutex_free(app->mutex);
    free(app);
    return 0;
}
```
Filter on `input.type` explicitly. A quick tap produces Press → Short → Release, and holding produces Press → Long → Repeat… → Release. If you match on `key` alone, the handler fires several times per press.

## Event-loop variant and ViewDispatcher integration

*compiled.* The same app on a FuriEventLoop. The timer callback now runs in the app thread, but the draw callback still runs in the GUI thread, so the mutex stays. Full source of the pattern: `applications/examples/example_event_loop/example_event_loop_multi.c`.

```c
static void input_queue_cb(FuriEventLoopObject* object, void* ctx) { // app thread
    LoopApp* app = ctx;
    InputEvent event;
    furi_check(furi_message_queue_get(object, &event, 0) == FuriStatusOk); // drain, never wait
    if(event.type == InputTypeShort && event.key == InputKeyBack) furi_event_loop_stop(app->loop);
}
static void tick_cb(void* ctx) { // app thread (FuriEventLoopTimer)
    LoopApp* app = ctx;
    furi_mutex_acquire(app->mutex, FuriWaitForever);
    app->ticks++;
    furi_mutex_release(app->mutex);
    view_port_update(app->view_port);
}

    // setup (in the thread that will run the loop)
    app->loop = furi_event_loop_alloc();
    app->input_queue = furi_message_queue_alloc(8, sizeof(InputEvent)); // input_callback puts InputEvent
    app->timer = furi_event_loop_timer_alloc(app->loop, tick_cb, FuriEventLoopTimerTypePeriodic, app);
    furi_event_loop_subscribe_message_queue(
        app->loop, app->input_queue, FuriEventLoopEventIn, input_queue_cb, app);
    /* ... view_port + gui_add_view_port as before ... */
    furi_event_loop_timer_start(app->timer, furi_ms_to_ticks(250));
    furi_event_loop_run(app->loop); // returns after furi_event_loop_stop() or FuriSignalExit

    // teardown
    /* ... gui_remove_view_port, view_port_free, furi_record_close(RECORD_GUI) ... */
    furi_event_loop_unsubscribe(app->loop, app->input_queue); // before freeing the queue
    furi_message_queue_free(app->input_queue);
    furi_event_loop_timer_free(app->timer);                   // before freeing the loop
    furi_event_loop_free(app->loop);
```

Attaching your own sources to a **ViewDispatcher** (it owns the loop; it allocates it in the thread that calls `view_dispatcher_alloc()`, which must also be the thread that calls `view_dispatcher_run()`):

```c
app->vd = view_dispatcher_alloc();
FuriEventLoop* loop = view_dispatcher_get_event_loop(app->vd);
app->poll_timer = furi_event_loop_timer_alloc(loop, poll_cb, FuriEventLoopTimerTypePeriodic, app);
app->worker_queue = furi_message_queue_alloc(4, sizeof(uint32_t)); // a worker thread puts here
furi_event_loop_subscribe_message_queue(loop, app->worker_queue, FuriEventLoopEventIn, worker_cb, app);
/* ... add views, attach to GUI ... */
furi_event_loop_timer_start(app->poll_timer, furi_ms_to_ticks(1000));
view_dispatcher_run(app->vd); // runs the loop. Never call furi_event_loop_run() on it yourself.

furi_event_loop_timer_free(app->poll_timer);              // your loop objects first...
furi_event_loop_unsubscribe(loop, app->worker_queue);
furi_message_queue_free(app->worker_queue);
/* ... view_dispatcher_remove_view(...) for every view, free modules ... */
view_dispatcher_free(app->vd);                            // ...then the dispatcher (frees its loop)
```
From another thread, use `view_dispatcher_send_custom_event(vd, id)` rather than touching views directly. It is a blocking `put` into a 16-slot queue, so it is not ISR-safe, and your custom-event callback handles it in the loop thread. `view_dispatcher_stop()` or `FuriSignalExit` ends `view_dispatcher_run()`.

## Teardown order cheat-sheet

1. Stop producers: stop timers, signal and **join** worker threads, `gui_remove_view_port` / `view_dispatcher_remove_view`, unsubscribe pubsubs.
2. Unsubscribe event-loop objects, free event-loop timers.
3. Free consumers and containers: queues, mutexes, view ports, views and modules, the loop or dispatcher.
4. Close records (`furi_record_close`). Free your app struct last.

Most "crash on exit" bugs are a callback firing into memory freed in the wrong order.

## Random numbers

`#include <furi_hal_random.h>`: `furi_hal_random_get()` returns a 32-bit hardware TRNG value; `furi_hal_random_fill_buf(buf, len)` fills a buffer. `rand()`/`random()` are overridden to use the same TRNG (masked to `RAND_MAX`), and **`srand()` is a no-op**, so you cannot get a reproducible sequence from them. Ship your own PRNG (e.g. xorshift) if you need deterministic replays.

## Variant notes (Momentum / Unleashed)

Verified by diffing SDK headers and `api_symbols.csv` of official 1.5.1, mntm-012 and unlshd-095:
- **Furi core API is identical for apps** in all three: every `furi_*` function used here is exported in each, and all examples above compiled unchanged on all three SDKs. Momentum exports a few extra `furi_hal_*` (RTC alarm, flash geometry, sub-GHz TX checks); Unleashed exports extra `furi_hal_*` (RTC alarm/PIN, NFC ISO15693, sub-GHz ext LEDs). None of them is a core primitive.
- Unleashed's `log.h` can compile out `FURI_LOG_D/T` when `LOGS_RELEASE_BUILD` is defined without `LOGS_DEBUG_BUILD`. Its ufbt SDK defines both, so **app debug logs still work** (verified: `FURI_LOG_D` is type-checked in Unleashed ufbt builds).
- Extra records: Momentum `RECORD_ASCII_EVENTS` (`<input/input.h>`). Unleashed `RECORD_DESKTOP`, `RECORD_GPS`, `RECORD_NETWORK`, `RECORD_INPUT_SETTINGS`. Using them makes the app non-portable.
- Momentum lacks `view_dispatcher_check_id` (official and Unleashed have it).
- API major versions differ (Momentum 87 vs 88). The loader rejects a FAP whose major API version differs from the firmware's, so build once per firmware with its own SDK. Use a separate `UFBT_HOME` per firmware and `ufbt update --index-url=<index>`, where `<index>` is `https://up.momentum-fw.dev/firmware/directory.json` (Momentum) or `https://up.unleashedflip.com/directory.json` (Unleashed); official uses the default.
