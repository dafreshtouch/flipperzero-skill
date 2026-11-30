/*
 * Menu-driven starter: ViewDispatcher (owns the views and the event loop) +
 * SceneManager (owns navigation). Each screen is a scene in scenes/; add one by
 * listing it in scenes/app_template_scene_config.h and writing its three handlers.
 */
#include "app_template.h"

#include <flipper_format/flipper_format.h>

static bool app_template_custom_event_callback(void* context, uint32_t event) {
    AppTemplate* app = context;
    return scene_manager_handle_custom_event(app->scene_manager, event);
}

static bool app_template_back_event_callback(void* context) {
    AppTemplate* app = context;
    // Returns false when the scene stack is empty, which stops the dispatcher (app exit).
    return scene_manager_handle_back_event(app->scene_manager);
}

static AppTemplate* app_template_alloc(void) {
    AppTemplate* app = malloc(sizeof(AppTemplate));
    memset(app, 0, sizeof(AppTemplate));

    app_template_settings_load(&app->settings);

    app->gui = furi_record_open(RECORD_GUI);
    app->notifications = furi_record_open(RECORD_NOTIFICATION);

    app->scene_manager = scene_manager_alloc(&app_template_scene_handlers, app);
    app->view_dispatcher = view_dispatcher_alloc();
    view_dispatcher_set_event_callback_context(app->view_dispatcher, app);
    view_dispatcher_set_custom_event_callback(
        app->view_dispatcher, app_template_custom_event_callback);
    view_dispatcher_set_navigation_event_callback(
        app->view_dispatcher, app_template_back_event_callback);

    app->submenu = submenu_alloc();
    view_dispatcher_add_view(
        app->view_dispatcher, AppTemplateViewSubmenu, submenu_get_view(app->submenu));

    app->variable_item_list = variable_item_list_alloc();
    view_dispatcher_add_view(
        app->view_dispatcher,
        AppTemplateViewVariableItemList,
        variable_item_list_get_view(app->variable_item_list));

    app->widget = widget_alloc();
    view_dispatcher_add_view(
        app->view_dispatcher, AppTemplateViewWidget, widget_get_view(app->widget));

    view_dispatcher_attach_to_gui(app->view_dispatcher, app->gui, ViewDispatcherTypeFullscreen);
    return app;
}

static void app_template_free(AppTemplate* app) {
    // Views must be removed from the dispatcher before the modules that own them are freed.
    view_dispatcher_remove_view(app->view_dispatcher, AppTemplateViewSubmenu);
    view_dispatcher_remove_view(app->view_dispatcher, AppTemplateViewVariableItemList);
    view_dispatcher_remove_view(app->view_dispatcher, AppTemplateViewWidget);
    submenu_free(app->submenu);
    variable_item_list_free(app->variable_item_list);
    widget_free(app->widget);

    view_dispatcher_free(app->view_dispatcher);
    scene_manager_free(app->scene_manager);

    furi_record_close(RECORD_NOTIFICATION);
    furi_record_close(RECORD_GUI);
    free(app);
}

int32_t app_template_main(void* p) {
    UNUSED(p);
    AppTemplate* app = app_template_alloc();

    scene_manager_next_scene(app->scene_manager, AppTemplateSceneMain);
    view_dispatcher_run(app->view_dispatcher); // blocks until the last scene is popped

    app_template_free(app);
    return 0;
}

/* ---------------------------------------------------------------- settings file */

void app_template_settings_load(AppTemplateSettings* settings) {
    // Defaults first, so a missing or corrupt file still leaves usable values.
    settings->vibro = true;
    settings->level = 2;

    Storage* storage = furi_record_open(RECORD_STORAGE);
    FlipperFormat* ff = flipper_format_file_alloc(storage);
    FuriString* filetype = furi_string_alloc();
    uint32_t version = 0;

    do {
        if(!flipper_format_file_open_existing(ff, APP_TEMPLATE_SETTINGS_PATH)) break;
        if(!flipper_format_read_header(ff, filetype, &version)) break;
        if(furi_string_cmp_str(filetype, APP_TEMPLATE_SETTINGS_FILETYPE) != 0 ||
           version != APP_TEMPLATE_SETTINGS_VERSION) {
            FURI_LOG_W(TAG, "settings: unexpected header, using defaults");
            break;
        }
        // Keys are read in the order they were written; FlipperFormat scans forward.
        flipper_format_read_bool(ff, "Vibro", &settings->vibro, 1);
        flipper_format_read_uint32(ff, "Level", &settings->level, 1);
    } while(false);

    furi_string_free(filetype);
    flipper_format_free(ff); // also closes the file
    furi_record_close(RECORD_STORAGE);
}

void app_template_settings_save(const AppTemplateSettings* settings) {
    Storage* storage = furi_record_open(RECORD_STORAGE);
    FlipperFormat* ff = flipper_format_file_alloc(storage);
    bool vibro = settings->vibro;
    uint32_t level = settings->level;

    // APP_DATA_PATH's folder is created on demand by the storage service.
    bool ok = flipper_format_file_open_always(ff, APP_TEMPLATE_SETTINGS_PATH) &&
              flipper_format_write_header_cstr(
                  ff, APP_TEMPLATE_SETTINGS_FILETYPE, APP_TEMPLATE_SETTINGS_VERSION) &&
              flipper_format_write_bool(ff, "Vibro", &vibro, 1) &&
              flipper_format_write_uint32(ff, "Level", &level, 1);
    if(!ok) FURI_LOG_E(TAG, "settings: save failed (SD card missing?)");

    flipper_format_free(ff);
    furi_record_close(RECORD_STORAGE);
}
