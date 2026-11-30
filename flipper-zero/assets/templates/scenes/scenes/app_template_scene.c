#include "app_template_scene.h"

// Handler tables built from app_template_scene_config.h, indexed by scene id.
#define ADD_SCENE(prefix, name, id) prefix##_scene_##name##_on_enter,
static void (*const app_template_on_enter_handlers[])(void*) = {
#include "app_template_scene_config.h"
};
#undef ADD_SCENE

#define ADD_SCENE(prefix, name, id) prefix##_scene_##name##_on_event,
static bool (*const app_template_on_event_handlers[])(void* context, SceneManagerEvent event) = {
#include "app_template_scene_config.h"
};
#undef ADD_SCENE

#define ADD_SCENE(prefix, name, id) prefix##_scene_##name##_on_exit,
static void (*const app_template_on_exit_handlers[])(void* context) = {
#include "app_template_scene_config.h"
};
#undef ADD_SCENE

const SceneManagerHandlers app_template_scene_handlers = {
    .on_enter_handlers = app_template_on_enter_handlers,
    .on_event_handlers = app_template_on_event_handlers,
    .on_exit_handlers = app_template_on_exit_handlers,
    .scene_num = AppTemplateSceneNum,
};
