#pragma once

#include <furi.h>
#include <gui/gui.h>
#include <gui/view_dispatcher.h>
#include <gui/scene_manager.h>
#include <gui/modules/submenu.h>
#include <gui/modules/variable_item_list.h>
#include <gui/modules/widget.h>
#include <notification/notification_messages.h>
#include <storage/storage.h>

#include "scenes/app_template_scene.h"

#define TAG "AppTemplate"

// APP_DATA_PATH resolves to /ext/apps_data/<appid>/ for this app.
#define APP_TEMPLATE_SETTINGS_PATH     APP_DATA_PATH("settings.conf")
#define APP_TEMPLATE_SETTINGS_FILETYPE "App Template Settings"
#define APP_TEMPLATE_SETTINGS_VERSION  1

// One id per view registered in the ViewDispatcher.
typedef enum {
    AppTemplateViewSubmenu,
    AppTemplateViewVariableItemList,
    AppTemplateViewWidget,
} AppTemplateView;

// Custom events sent from view callbacks to the current scene.
typedef enum {
    AppTemplateEventMenuSettings,
    AppTemplateEventMenuNotify,
    AppTemplateEventMenuAbout,
} AppTemplateEvent;

typedef struct {
    bool vibro;
    uint32_t level; // index into the "Level" option list
} AppTemplateSettings;

typedef struct {
    Gui* gui;
    NotificationApp* notifications;
    ViewDispatcher* view_dispatcher;
    SceneManager* scene_manager;

    Submenu* submenu;
    VariableItemList* variable_item_list;
    Widget* widget;

    AppTemplateSettings settings;
} AppTemplate;

void app_template_settings_load(AppTemplateSettings* settings);
void app_template_settings_save(const AppTemplateSettings* settings);
