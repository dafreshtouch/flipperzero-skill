#include "../app_template.h"

void app_template_scene_about_on_enter(void* context) {
    AppTemplate* app = context;
    widget_add_text_scroll_element(
        app->widget,
        0,
        0,
        128,
        64,
        "\e#App Template\n"
        "A starter app built with\n"
        "ViewDispatcher + SceneManager.\n\n"
        "Settings are saved to\n"
        "/ext/apps_data/app_template/\n\n"
        "Press Back to return.");
    view_dispatcher_switch_to_view(app->view_dispatcher, AppTemplateViewWidget);
}

bool app_template_scene_about_on_event(void* context, SceneManagerEvent event) {
    UNUSED(context);
    UNUSED(event);
    return false;
}

void app_template_scene_about_on_exit(void* context) {
    AppTemplate* app = context;
    widget_reset(app->widget);
}
