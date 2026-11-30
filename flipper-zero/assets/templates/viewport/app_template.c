/*
 * ViewPort starter: one full-screen canvas, input forwarded to the main loop through a
 * message queue. Good base for games, gauges and anything with custom drawing.
 *
 * Threads involved:
 *   - draw_callback / input_callback run in the GUI service thread: keep them short,
 *     never block, never call furi_delay_* or wait on the main loop.
 *   - app_template_main runs in the app thread and owns all state changes.
 * The mutex protects the state the draw callback reads.
 */
#include <furi.h>
#include <gui/gui.h>
#include <input/input.h>
#include <notification/notification_messages.h>

#include "app_template_icons.h" // generated from images/ by the build

#define TAG "AppTemplate" // log tag: view with `log` in the CLI (ufbt cli)

typedef struct {
    int32_t counter;
} AppTemplateState;

typedef struct {
    Gui* gui;
    NotificationApp* notifications;
    ViewPort* view_port;
    FuriMessageQueue* input_queue;
    FuriMutex* mutex;
    AppTemplateState state;
} AppTemplate;

static void app_template_draw_callback(Canvas* canvas, void* context) {
    AppTemplate* app = context;

    furi_check(furi_mutex_acquire(app->mutex, FuriWaitForever) == FuriStatusOk);
    int32_t counter = app->state.counter;
    furi_mutex_release(app->mutex);

    char text[16];
    snprintf(text, sizeof(text), "%ld", (long)counter);

    canvas_clear(canvas);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str_aligned(canvas, 64, 2, AlignCenter, AlignTop, "App Template");
    canvas_set_font(canvas, FontBigNumbers);
    canvas_draw_str_aligned(canvas, 64, 32, AlignCenter, AlignCenter, text);
    canvas_set_font(canvas, FontSecondary);
    canvas_draw_str_aligned(canvas, 64, 63, AlignCenter, AlignBottom, "Up/Down change, OK blink");
}

static void app_template_input_callback(InputEvent* event, void* context) {
    AppTemplate* app = context;
    // Copy the event into the queue; the main loop does the real work. Timeout 0: this runs in
    // the GUI thread, which must never block (if the queue is full, dropping a key is harmless).
    furi_message_queue_put(app->input_queue, event, 0);
}

static AppTemplate* app_template_alloc(void) {
    AppTemplate* app = malloc(sizeof(AppTemplate)); // malloc never returns NULL on Flipper
    memset(app, 0, sizeof(AppTemplate));

    app->input_queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    app->mutex = furi_mutex_alloc(FuriMutexTypeNormal);

    app->view_port = view_port_alloc();
    view_port_draw_callback_set(app->view_port, app_template_draw_callback, app);
    view_port_input_callback_set(app->view_port, app_template_input_callback, app);

    app->gui = furi_record_open(RECORD_GUI);
    app->notifications = furi_record_open(RECORD_NOTIFICATION);
    gui_add_view_port(app->gui, app->view_port, GuiLayerFullscreen);
    return app;
}

static void app_template_free(AppTemplate* app) {
    // Reverse order of allocation. The view port must leave the GUI before it is freed,
    // otherwise the GUI thread may call into freed memory.
    view_port_enabled_set(app->view_port, false);
    gui_remove_view_port(app->gui, app->view_port);
    view_port_free(app->view_port);

    furi_record_close(RECORD_NOTIFICATION);
    furi_record_close(RECORD_GUI);

    furi_mutex_free(app->mutex);
    furi_message_queue_free(app->input_queue);
    free(app);
}

int32_t app_template_main(void* p) {
    UNUSED(p);
    AppTemplate* app = app_template_alloc();
    FURI_LOG_I(TAG, "started");

    InputEvent event;
    bool running = true;
    while(running) {
        // A timeout lets the loop do periodic work (animations, polling) if needed.
        if(furi_message_queue_get(app->input_queue, &event, 100) != FuriStatusOk) continue;

        // Short = press+release; Repeat = held down. Ignore Press/Release/Long here.
        if(event.type != InputTypeShort && event.type != InputTypeRepeat) continue;

        furi_check(furi_mutex_acquire(app->mutex, FuriWaitForever) == FuriStatusOk);
        switch(event.key) {
        case InputKeyUp:
            app->state.counter++;
            break;
        case InputKeyDown:
            app->state.counter--;
            break;
        case InputKeyOk:
            notification_message(app->notifications, &sequence_blink_blue_100);
            break;
        case InputKeyBack:
            running = false;
            break;
        default:
            break;
        }
        furi_mutex_release(app->mutex);
        view_port_update(app->view_port); // request a redraw
    }

    FURI_LOG_I(TAG, "exiting");
    app_template_free(app);
    return 0;
}
