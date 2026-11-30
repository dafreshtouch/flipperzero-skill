---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

J'ai codé une app avec ufbt (SDK officiel par défaut). Deux problèmes :
1) sur mon Flipper en Momentum mntm-012 elle refuse de se lancer : « Update Firmware to use with this Application (ApiTooNew) ». Pourtant mon firmware est à jour.
2) sur le Flipper officiel de ma sœur, elle plante quand on quitte l'app (écran de crash).

Voilà ma fonction de nettoyage :

```c
static void my_app_free(MyApp* app) {
    submenu_free(app->submenu);
    widget_free(app->widget);
    view_dispatcher_remove_view(app->view_dispatcher, MyAppViewSubmenu);
    view_dispatcher_remove_view(app->view_dispatcher, MyAppViewWidget);
    view_dispatcher_free(app->view_dispatcher);
    scene_manager_free(app->scene_manager);
    furi_record_close(RECORD_GUI);
    free(app);
}
```

Qu'est-ce qui ne va pas et comment je corrige ?
