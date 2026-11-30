#include "../app_template.h"

// Submenu callbacks run in the GUI thread: just forward an event to the scene.
static void app_template_scene_main_submenu_callback(void* context, uint32_t index) {
    AppTemplate* app = context;
    view_dispatcher_send_custom_event(app->view_dispatcher, index);
}

void app_template_scene_main_on_enter(void* context) {
    AppTemplate* app = context;
    Submenu* submenu = app->submenu;

    submenu_set_header(submenu, "App Template");
    submenu_add_item(
        submenu, "Settings", AppTemplateEventMenuSettings, app_template_scene_main_submenu_callback, app);
    submenu_add_item(
        submenu, "Notify", AppTemplateEventMenuNotify, app_template_scene_main_submenu_callback, app);
    submenu_add_item(
        submenu, "About", AppTemplateEventMenuAbout, app_template_scene_main_submenu_callback, app);

    // Restore the cursor when coming back from a child scene.
    submenu_set_selected_item(
        submenu, scene_manager_get_scene_state(app->scene_manager, AppTemplateSceneMain));
    view_dispatcher_switch_to_view(app->view_dispatcher, AppTemplateViewSubmenu);
}

bool app_template_scene_main_on_event(void* context, SceneManagerEvent event) {
    AppTemplate* app = context;
    if(event.type != SceneManagerEventTypeCustom) return false; // let Back pop the scene

    scene_manager_set_scene_state(app->scene_manager, AppTemplateSceneMain, event.event);
    switch(event.event) {
    case AppTemplateEventMenuSettings:
        scene_manager_next_scene(app->scene_manager, AppTemplateSceneSettings);
        return true;
    case AppTemplateEventMenuAbout:
        scene_manager_next_scene(app->scene_manager, AppTemplateSceneAbout);
        return true;
    case AppTemplateEventMenuNotify:
        notification_message(
            app->notifications,
            app->settings.vibro ? &sequence_single_vibro : &sequence_blink_green_100);
        return true;
    default:
        return false;
    }
}

void app_template_scene_main_on_exit(void* context) {
    AppTemplate* app = context;
    submenu_reset(app->submenu); // modules are shared between scenes: always clean up
}
