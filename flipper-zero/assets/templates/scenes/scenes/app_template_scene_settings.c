#include "../app_template.h"

static const char* const vibro_text[] = {"OFF", "ON"};
static const char* const level_text[] = {"1", "2", "3", "4", "5"};
#define LEVEL_COUNT COUNT_OF(level_text)

static void app_template_scene_settings_vibro_changed(VariableItem* item) {
    AppTemplate* app = variable_item_get_context(item);
    uint8_t index = variable_item_get_current_value_index(item);
    app->settings.vibro = index == 1;
    variable_item_set_current_value_text(item, vibro_text[index]);
}

static void app_template_scene_settings_level_changed(VariableItem* item) {
    AppTemplate* app = variable_item_get_context(item);
    uint8_t index = variable_item_get_current_value_index(item);
    app->settings.level = index;
    variable_item_set_current_value_text(item, level_text[index]);
}

void app_template_scene_settings_on_enter(void* context) {
    AppTemplate* app = context;
    VariableItemList* list = app->variable_item_list;

    VariableItem* item = variable_item_list_add(
        list, "Vibration", 2, app_template_scene_settings_vibro_changed, app);
    variable_item_set_current_value_index(item, app->settings.vibro ? 1 : 0);
    variable_item_set_current_value_text(item, vibro_text[app->settings.vibro ? 1 : 0]);

    if(app->settings.level >= LEVEL_COUNT) app->settings.level = 0; // guard old/corrupt files
    item = variable_item_list_add(
        list, "Level", LEVEL_COUNT, app_template_scene_settings_level_changed, app);
    variable_item_set_current_value_index(item, app->settings.level);
    variable_item_set_current_value_text(item, level_text[app->settings.level]);

    view_dispatcher_switch_to_view(app->view_dispatcher, AppTemplateViewVariableItemList);
}

bool app_template_scene_settings_on_event(void* context, SceneManagerEvent event) {
    UNUSED(context);
    UNUSED(event);
    return false; // Back is handled by the scene manager (pops this scene)
}

void app_template_scene_settings_on_exit(void* context) {
    AppTemplate* app = context;
    app_template_settings_save(&app->settings);
    variable_item_list_reset(app->variable_item_list);
}
