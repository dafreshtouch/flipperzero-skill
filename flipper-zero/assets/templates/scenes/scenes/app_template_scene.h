#pragma once

#include <gui/scene_manager.h>

// Scene ids
#define ADD_SCENE(prefix, name, id) AppTemplateScene##id,
typedef enum {
#include "app_template_scene_config.h"
    AppTemplateSceneNum,
} AppTemplateScene;
#undef ADD_SCENE

extern const SceneManagerHandlers app_template_scene_handlers;

// on_enter handlers
#define ADD_SCENE(prefix, name, id) void prefix##_scene_##name##_on_enter(void*);
#include "app_template_scene_config.h"
#undef ADD_SCENE

// on_event handlers
#define ADD_SCENE(prefix, name, id) \
    bool prefix##_scene_##name##_on_event(void* context, SceneManagerEvent event);
#include "app_template_scene_config.h"
#undef ADD_SCENE

// on_exit handlers
#define ADD_SCENE(prefix, name, id) void prefix##_scene_##name##_on_exit(void* context);
#include "app_template_scene_config.h"
#undef ADD_SCENE
