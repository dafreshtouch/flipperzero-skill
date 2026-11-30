# Storage, files and app data

What's here: the Storage API (files, directories, common ops), path macros and the `/data` `/assets` aliases, SD-card handling, FlipperFormat for settings and key/value files, the DialogsApp file browser, streams, and bundled read-only assets.
Read it whenever an app reads or writes anything on the SD card, persists settings, or lets the user pick a file.

Code marked *compiled* was built with ufbt against official SDK 1.5.1 (API 88.2), Momentum mntm-012 and Unleashed unlshd-095. It was not run on hardware.

## Contents

1. [Mental model](#mental-model)
2. [Paths and aliases](#paths-and-aliases)
3. [SD card absent or removed](#sd-card-absent-or-removed)
4. [File API](#file-api)
5. [Common operations](#common-operations)
6. [Directories](#directories)
7. [Streams: when and how](#streams-when-and-how)
8. [FlipperFormat](#flipperformat)
9. [Complete settings save/load example](#complete-settings-saveload-example)
10. [File browser dialog](#file-browser-dialog)
11. [Bundled read-only assets](#bundled-read-only-assets)
12. [Variant notes (Momentum / Unleashed)](#variant-notes-momentum--unleashed)

## Mental model

- `Storage* storage = furi_record_open(RECORD_STORAGE);` (`#include <storage/storage.h>`), and `furi_record_close(RECORD_STORAGE)` when done.
- Every call is a **synchronous message to the storage service thread**. The SD card is on SPI, so calls are slow and they block. Do file I/O in your app thread or a worker. **Never do it in a ViewPort draw/input callback** (that stalls the GUI) **or in a FuriTimer callback** (that stalls every system timer, and `/data` resolves to the wrong folder there, see below).
- The filesystem is **FAT on the SD card** (`/ext`): names are case-insensitive, long names up to 255 chars, and there are no permissions or symlinks.
- **There is no separate internal flash filesystem anymore.** `/int/...` is transparently redirected to `/ext/.int/...` (official `applications/services/storage/storage_processing.c`; the `/ext/.int` string is also in Momentum and Unleashed firmware). Consequence: without an SD card, `/int` is unavailable too. `/any/...` is deprecated, logs a warning and maps to `/ext`.
- APIs return `bool` or `FS_Error`. Get details with `storage_file_get_error(file)` / `storage_file_get_error_desc(file)` (before closing) or `storage_error_get_desc(err)`.

| `FS_Error` | Meaning |
|---|---|
| `FSE_OK` | success |
| `FSE_NOT_READY` | no SD card / not mounted |
| `FSE_EXIST` / `FSE_NOT_EXIST` | already exists / missing |
| `FSE_INVALID_PARAMETER`, `FSE_INVALID_NAME` | bad args or path (also returned by `rename` for a missing source) |
| `FSE_DENIED` | e.g. removing a non-empty dir, writing a read-only handle |
| `FSE_ALREADY_OPEN` | path is open elsewhere (see the deadlock note under [File API](#file-api)) |
| `FSE_INTERNAL`, `FSE_NOT_IMPLEMENTED` | other |

## Paths and aliases

| Macro | Expands to | Resolves to |
|---|---|---|
| `EXT_PATH("x/y")` | `"/ext/x/y"` | SD card |
| `INT_PATH("x")` | `"/int/x"` | `/ext/.int/x` (legacy alias) |
| `APP_DATA_PATH("cfg.conf")` | `"/data/cfg.conf"` | `/ext/apps_data/<app>/cfg.conf`: **your app's writable folder** |
| `APP_ASSETS_PATH("lvl1.txt")` | `"/assets/lvl1.txt"` | `/ext/apps_assets/<app>/lvl1.txt`: **read-only bundled files** |
| `STORAGE_APP_DATA_PATH_PREFIX`, `STORAGE_APP_ASSETS_PATH_PREFIX`, `STORAGE_EXT_PATH_PREFIX` | `"/data"`, `"/assets"`, `"/ext"` | the directories themselves (use these instead of `APP_DATA_PATH("")`, which leaves a trailing slash) |

How the aliases really work (`storage_process_alias()` in the storage service):
- The storage service rewrites `/data` and `/assets` **using the appid of the calling thread**. For a `.fap` the loader sets that appid from the **.fap file name without extension**, not from `application.fam`. They normally match because ufbt names the file `<appid>.fap`, but a renamed `.fap` gets a different data folder.
- Threads you create inherit your appid, so workers are fine. The **GUI thread and the timer service thread are not yours**. In a FuriTimer callback, `/data` resolves to `/ext/apps_data/system`.
- `/ext/apps_data/<app>` is **auto-created** on file open, dir open and mkdir through `/data`. It is not created on stat or exists. Sub-folders you must create yourself.
- Need the real path (to show the user, or to store it)? `storage_common_resolve_path_and_ensure_app_directory(storage, furi_string)` rewrites it in place. The file browser does this to its paths too, so the paths it returns are real `/ext/...` paths.
- Path helpers (`<toolbox/path.h>`): `path_extract_filename(FuriString* path, FuriString* out, bool trim_ext)`, `path_extract_filename_no_ext(const char*, FuriString*)`, `path_extract_dirname`, `path_extract_basename`, `path_extract_extension(FuriString*, char* ext, size_t max)`, `path_append(FuriString*, const char*)`, `path_concat(const char*, const char*, FuriString* out)`.

Conventions: per-app private data → `APP_DATA_PATH`. User-facing files of a well-known type go in the standard folders (`EXT_PATH("infrared")`, `EXT_PATH("subghz")`, `EXT_PATH("nfc")`, `EXT_PATH("lfrfid")`, `EXT_PATH("ibutton")`, `EXT_PATH("badusb")`) so the built-in apps can open them.

## SD card absent or removed

```c
// compiled
bool sd_ready(void) {
    Storage* storage = furi_record_open(RECORD_STORAGE);
    bool ready = storage_sd_status(storage) == FSE_OK; // FSE_NOT_READY when no/unmounted card
    furi_record_close(RECORD_STORAGE);
    if(!ready) {
        DialogsApp* dialogs = furi_record_open(RECORD_DIALOGS);
        dialog_message_show_storage_error(dialogs, "SD card not\nmounted"); // blocks until dismissed
        furi_record_close(RECORD_DIALOGS);
    }
    return ready;
}
```
- Check once at startup. A FAP is itself loaded from the SD card, so the card is normally present, but it can be unmounted or ejected while the app runs. Every call then fails with `FSE_NOT_READY` (no crash), so keep checking return values.
- To react live: `furi_pubsub_subscribe(storage_get_pubsub(storage), cb, ctx)`. The callback receives `const StorageEvent*` with `.type` = `StorageEventTypeCardMount`, `CardUnmount`, `CardMountError`, `FileClose` or `DirClose`. It runs in the storage thread, so only forward the event. Unsubscribe before exit.
- `storage_sd_info(storage, &SDInfo)` gives label, FS type and `kb_total`/`kb_free`. `storage_common_fs_info(storage, "/ext", &total, &free)` returns bytes as `uint64_t`.

## File API

```c
File* file = storage_file_alloc(storage);             // reusable handle; open/close many times
bool ok = storage_file_open(file, path, FSAM_READ, FSOM_OPEN_EXISTING);
size_t n = storage_file_read(file, buf, len);         // returns bytes actually read
size_t w = storage_file_write(file, data, len);       // returns bytes actually written
storage_file_seek(file, offset /*uint32_t*/, true /*from_start*/);  // false: relative to current
uint64_t pos = storage_file_tell(file), size = storage_file_size(file);
storage_file_truncate(file);                          // cut at current position
storage_file_sync(file);                              // flush cache to card
bool end = storage_file_eof(file);
storage_file_close(file);                             // ALWAYS, even when open failed
storage_file_free(file);                              // closes if still open
```

| `FS_AccessMode` | | `FS_OpenMode` (FatFS semantics) | |
|---|---|---|---|
| `FSAM_READ` | read | `FSOM_OPEN_EXISTING` | open, fail if missing |
| `FSAM_WRITE` | write | `FSOM_OPEN_ALWAYS` | open or create. **Does not truncate**: writing over a longer file leaves the old tail. |
| `FSAM_READ_WRITE` | both | `FSOM_OPEN_APPEND` | open or create, position at EOF |
| | | `FSOM_CREATE_NEW` | create, fail with `FSE_EXIST` if present |
| | | `FSOM_CREATE_ALWAYS` | create or **truncate to 0** (use this to overwrite a file) |

Rules and gotchas:
- **Close even if open failed** (documented requirement). The handle keeps state until closed. Then reuse it or free it.
- **Opening a path that is already open blocks forever.** On `FSE_ALREADY_OPEN`, `storage_file_open()` / `storage_dir_open()` wait for *someone* to close it. If the holder is your own thread (two handles to one file, or a forgotten close), the app deadlocks silently. `storage_common_remove` on an open path does not wait; it returns `FSE_ALREADY_OPEN`. Keep one handle per path, and close it before reopening, copying, renaming or removing.
- Reads and writes may be short. Loop until done or 0, then check `storage_file_get_error()`. Calls larger than 65535 bytes are chunked internally.
- A read loop (*compiled*):
```c
uint8_t buf[64];
size_t n;
while((n = storage_file_read(file, buf, sizeof(buf))) > 0) { /* consume n bytes */ }
if(storage_file_get_error(file) != FSE_OK) { /* I/O error, not EOF */ }
```
- `storage_file_exists(storage, path)` is true only for files. `storage_dir_exists` is true only for dirs. `storage_common_exists` is true for either.
- `storage_file_copy_to_file(src, dst, size)` copies between two open files from their current positions.

## Common operations

| Function | Behavior |
|---|---|
| `storage_common_stat(storage, path, &FileInfo)` → `FS_Error` | `FileInfo.flags` (`FSF_DIRECTORY`; test with `file_info_is_dir(&info)`) and `.size` (`uint64_t`). `fileinfo` may be NULL to test existence. |
| `storage_common_timestamp(storage, path, &uint32)` | Time of the **last write anywhere on that storage**: a storage-wide change marker, *not* a per-file mtime. The API has no per-file modification time (`FileInfo` holds only flags and size). |
| `storage_common_mkdir(storage, path)` | **One level only**: the parent must exist. Returns `FSE_EXIST` if it already exists. |
| `storage_simply_mkdir(storage, path)` → `bool` | mkdir where "already exists" counts as success. Still one level, so call it per level. |
| `storage_common_remove(storage, path)` | file or **empty** dir; the target must not be open |
| `storage_simply_remove(storage, path)` → `bool` | like remove, true if already gone |
| `storage_simply_remove_recursive(storage, path)` → `bool` | delete a whole tree |
| `storage_common_copy(storage, from, to)` | Copies a file, or a dir recursively. **Fails with `FSE_EXIST` if the destination file exists.** |
| `storage_common_rename(storage, from, to)` | Overwrites an existing destination file. **Implemented as copy + recursive delete** (official source), so it is slow for big files and dirs and **not atomic**. A missing source gives `FSE_INVALID_NAME`. |
| `storage_common_merge(storage, from, to)` | copy a dir's contents into another, renaming conflicts |
| `storage_common_migrate(storage, from, to)` | merge, then delete the source |
| `storage_common_equivalent_path`, `storage_common_is_subdir` | alias- and case-aware path comparisons |
| `storage_get_next_filename(storage, dir, "capture", ".txt", out, max_len)` | Writes the first free **name without dir or extension** (`capture`, `capture1`, …) into `out`. |

## Directories

*compiled*. Single level:
```c
void list_dir(Storage* storage, const char* dir_path) {
    File* dir = storage_file_alloc(storage);
    if(storage_dir_open(dir, dir_path)) {
        FileInfo info;
        char name[256];                                     // FAT long names are <= 255 chars
        while(storage_dir_read(dir, &info, name, sizeof(name))) { // name only, no path
            if(file_info_is_dir(&info)) FURI_LOG_I(TAG, "[D] %s", name);
            else FURI_LOG_I(TAG, "[F] %s (%lu)", name, (uint32_t)info.size);
        }
    }
    storage_dir_close(dir);                                 // ALWAYS, even if open failed
    storage_file_free(dir);
}
```
- `storage_dir_read` returns false at the end (the error is then `FSE_NOT_EXIST`). Order is FAT order, not sorted.
- **`storage_dir_rewind` is not exported to apps** (APPCHK rejects it). To iterate again, close and reopen.
- The directory counts as "open" until closed, and the same deadlock rule as files applies.

Recursive walk with `<toolbox/dir_walk.h>` (*compiled*). The filter only decides which entries are *returned*. Recursion into sub-dirs happens regardless.
```c
static bool only_txt(const char* name, FileInfo* info, void* ctx) {
    UNUSED(ctx);
    if(file_info_is_dir(info)) return false;      // hide dirs from results (still descended)
    size_t len = strlen(name);
    return len > 4 && strcmp(name + len - 4, ".txt") == 0;
}
void walk_tree(Storage* storage, const char* root) {
    DirWalk* walk = dir_walk_alloc(storage);
    dir_walk_set_recursive(walk, true);
    dir_walk_set_filter_cb(walk, only_txt, NULL);
    FuriString* path = furi_string_alloc();
    FileInfo info;
    if(dir_walk_open(walk, root)) {
        while(dir_walk_read(walk, path, &info) == DirWalkOK) {   // DirWalkLast / DirWalkError end it
            FURI_LOG_I(TAG, "%s", furi_string_get_cstr(path));   // full path
        }
    }
    dir_walk_close(walk);
    dir_walk_free(walk);
    furi_string_free(path);
}
```

## Streams: when and how

`<toolbox/stream/stream.h>` gives a uniform `Stream*` over a file, a buffered file or a string. Use streams for **text and line-oriented work**. Use raw `File*` for binary blocks.

| Constructor | Open / close | Use for |
|---|---|---|
| `file_stream_alloc(storage)` | `file_stream_open(s, path, FSAM_*, FSOM_*)` / `file_stream_close(s)` | Writing text. Insert/delete in the middle of a file. |
| `buffered_file_stream_alloc(storage)` | `buffered_file_stream_open(...)` / `buffered_file_stream_close(s)`, `buffered_file_stream_sync(s)` | **Reading** big files line by line or char by char: far fewer storage calls |
| `string_stream_alloc()` | none needed | building or parsing text in RAM |

Common ops: `stream_read_line(s, FuriString*)` (keeps the `\n`/`\r\n`; returns false at EOF), `stream_read`, `stream_write`, `stream_write_cstring`, `stream_write_format(s, fmt, ...)`, `stream_seek(s, off, StreamOffsetFromStart|FromCurrent|FromEnd)`, `stream_rewind`, `stream_tell`, `stream_size`, `stream_eof`, `stream_insert*`, `stream_delete`, `stream_copy_full`, `stream_load_from_file`, `stream_save_to_file`. **`stream_free(s)` also frees the underlying `File`** (it closes it if open). As with files, call the matching close even if open failed.

*compiled*:
```c
void read_lines(Storage* storage, const char* path) {
    Stream* stream = buffered_file_stream_alloc(storage);
    FuriString* line = furi_string_alloc();
    if(buffered_file_stream_open(stream, path, FSAM_READ, FSOM_OPEN_EXISTING)) {
        while(stream_read_line(stream, line)) {
            furi_string_trim(line);                       // strip "\r\n" and spaces
            FURI_LOG_I(TAG, "> %s", furi_string_get_cstr(line));
        }
    }
    buffered_file_stream_close(stream);
    stream_free(stream);
    furi_string_free(line);
}

void write_text(Storage* storage) {
    Stream* stream = file_stream_alloc(storage);
    if(file_stream_open(stream, APP_DATA_PATH("report.csv"), FSAM_WRITE, FSOM_CREATE_ALWAYS)) {
        stream_write_cstring(stream, "key,value\n");
        stream_write_format(stream, "%s,%lu\n", "count", (uint32_t)3);
    }
    file_stream_close(stream);
    stream_free(stream);
}
```

## FlipperFormat

`<flipper_format/flipper_format.h>` (`lib/flipper_format/`). This is the line-based `Key: value` format used by every Flipper data file (`.ir`, `.sub`, `.nfc`, `.rfid`, `.ibtn`, settings). Use it for your own settings so users can read and edit them.
```
Filetype: Storage Demo Settings
Version: 2
# Volume 0..10
Volume: 5
Vibro: true
Nickname: flipper
Key: 00 1A FF 03
Speed: 1.000000
```
- Separator is `": "`, `#` lines are comments, keys are case-sensitive and may contain spaces. LF is written; CR is tolerated on read.

**Allocation and opening** (all `bool`; free with `flipper_format_free()`, which also closes the file):

| Alloc | Open functions |
|---|---|
| `flipper_format_file_alloc(storage)` | `_file_open_existing`, `_file_open_always` (create/**truncate**), `_file_open_new` (fail if exists), `_file_open_append`; `_file_close` |
| `flipper_format_buffered_file_alloc(storage)` | `_buffered_file_open_existing`, `_buffered_file_open_always`; `_buffered_file_close`. Faster for reading large files. |
| `flipper_format_string_alloc()` | in-memory, no open needed; `flipper_format_get_raw_stream(ff)` to access the text |

**Typed read/write** (`key`, pointer to array, element count; count is `uint16_t`):

| Type | Write | Read | On-disk form |
|---|---|---|---|
| header | `write_header_cstr(ff, "Type", ver)` | `read_header(ff, FuriString* type, uint32_t* ver)` | `Filetype:` + `Version:` lines |
| string | `write_string_cstr(ff, k, "s")` / `write_string(ff, k, FuriString*)` | `read_string(ff, k, FuriString*)` | rest of line |
| uint32 / int32 | `write_uint32(ff, k, &v, n)` / `write_int32` | `read_uint32(ff, k, &v, n)` / `read_int32` | decimal, space-separated |
| bool | `write_bool` | `read_bool` | `true`/`false`. **Anything not "true" (case-insensitive) reads as false, with no error.** |
| float | `write_float` | `read_float` | `%f` (6 decimals) |
| bytes | `write_hex(ff, k, buf, len)` | `read_hex(ff, k, buf, len)` | `A4 B3 ...` |
| uint64 | `write_hex_uint64` | `read_hex_uint64` | 16 hex digits |
| comment / blank | `write_comment_cstr`, `write_empty_line` | n/a | `# ...` |

All names above carry the `flipper_format_` prefix. Reading `n` values fails if the line has fewer than `n`. For variable-length arrays call `flipper_format_get_value_count(ff, key, &count)` first: it restores the cursor and doesn't consume the key.

**The cursor gotcha (most common FlipperFormat bug).** Reads search **forward from the current position, with no wrap-around**. Consequences:
- Read keys **in the order they appear in the file**. Reading `B` and then `A` fails when `A` comes before `B`.
- **A failed lookup leaves the cursor at EOF**, so every later read also fails. Before reading an optional key (one older file versions may lack), call `flipper_format_rewind(ff)`, and treat a failure as "use the default".
- `flipper_format_key_exist(ff, key)` searches from the start and restores the cursor, which makes it safe for optional keys.
- `flipper_format_set_strict_mode(ff, true)` makes a read fail if the *next* key isn't the requested one, instead of skipping ahead. The default is false.

**Editing in place:** `flipper_format_update_*(ff, key, ...)` (first match, searched from the start), `flipper_format_insert_or_update_*` (appends if missing), `flipper_format_delete_key`. Each rewrites the file tail, so for many changes just rewrite the whole file with `open_always`.

**Versioning:** write `Filetype` and `Version` first. On load, reject unknown file types and versions newer than you understand. When you add a key in a later version, read it as optional (rewind first) and keep the version number meaningful.

## Complete settings save/load example

*compiled* (whole file: save, load with version check, defaults, optional key, in-place update).
```c
#include <furi.h>
#include <storage/storage.h>
#include <flipper_format/flipper_format.h>

#define SETTINGS_PATH     APP_DATA_PATH("settings.conf") // dir auto-created on open
#define SETTINGS_FILETYPE "Storage Demo Settings"
#define SETTINGS_VERSION  2

typedef struct {
    uint32_t volume;   // v1
    bool vibro;        // v1
    char nickname[32]; // v1
    uint8_t key[4];    // v1
    float speed;       // added in v2: optional when loading v1 files
} Settings;

static void settings_defaults(Settings* s) {
    s->volume = 5;
    s->vibro = true;
    strlcpy(s->nickname, "flipper", sizeof(s->nickname));
    memset(s->key, 0, sizeof(s->key));
    s->speed = 1.0f;
}

bool settings_save(const Settings* s) {
    Storage* storage = furi_record_open(RECORD_STORAGE);
    FlipperFormat* ff = flipper_format_file_alloc(storage);
    bool ok = false;
    do {
        if(!flipper_format_file_open_always(ff, SETTINGS_PATH)) break; // truncates
        if(!flipper_format_write_header_cstr(ff, SETTINGS_FILETYPE, SETTINGS_VERSION)) break;
        if(!flipper_format_write_comment_cstr(ff, "Volume 0..10")) break;
        if(!flipper_format_write_uint32(ff, "Volume", &s->volume, 1)) break;
        if(!flipper_format_write_bool(ff, "Vibro", &s->vibro, 1)) break;
        if(!flipper_format_write_string_cstr(ff, "Nickname", s->nickname)) break;
        if(!flipper_format_write_hex(ff, "Key", s->key, sizeof(s->key))) break;
        if(!flipper_format_write_float(ff, "Speed", &s->speed, 1)) break;
        ok = true;
    } while(false);
    flipper_format_free(ff); // closes the file
    furi_record_close(RECORD_STORAGE);
    return ok;
}

bool settings_load(Settings* out) {
    Settings s;
    settings_defaults(&s);
    Storage* storage = furi_record_open(RECORD_STORAGE);
    FlipperFormat* ff = flipper_format_file_alloc(storage);
    FuriString* tmp = furi_string_alloc();
    uint32_t version = 0;
    bool ok = false;
    do {
        if(!flipper_format_file_open_existing(ff, SETTINGS_PATH)) break;
        if(!flipper_format_read_header(ff, tmp, &version)) break;
        if(!furi_string_equal(tmp, SETTINGS_FILETYPE)) break;
        if(version < 1 || version > SETTINGS_VERSION) break;
        // Required keys, in file order
        if(!flipper_format_read_uint32(ff, "Volume", &s.volume, 1)) break;
        if(!flipper_format_read_bool(ff, "Vibro", &s.vibro, 1)) break;
        if(!flipper_format_read_string(ff, "Nickname", tmp)) break;
        strlcpy(s.nickname, furi_string_get_cstr(tmp), sizeof(s.nickname));
        if(!flipper_format_read_hex(ff, "Key", s.key, sizeof(s.key))) break;
        // Optional key: rewind so its absence can't poison other reads
        flipper_format_rewind(ff);
        if(!flipper_format_read_float(ff, "Speed", &s.speed, 1)) s.speed = 1.0f;
        ok = true;
    } while(false);
    furi_string_free(tmp);
    flipper_format_free(ff);
    furi_record_close(RECORD_STORAGE);
    if(s.volume > 10) s.volume = 10; // validate: users can edit the file
    if(ok) *out = s;                 // all-or-nothing
    return ok;
}

bool settings_update_volume(uint32_t volume) { // edit one key in place
    Storage* storage = furi_record_open(RECORD_STORAGE);
    FlipperFormat* ff = flipper_format_file_alloc(storage);
    bool ok = flipper_format_file_open_existing(ff, SETTINGS_PATH) &&
              flipper_format_insert_or_update_uint32(ff, "Volume", &volume, 1);
    flipper_format_free(ff);
    furi_record_close(RECORD_STORAGE);
    return ok;
}

// Usage in the app thread:
//   Settings st; if(!settings_load(&st)) { settings_defaults(&st); settings_save(&st); }
```
`strlcpy` and `memset` come in via `<furi.h>`. Call these from the app thread or a worker, never from GUI or timer callbacks.

## File browser dialog

`<dialogs/dialogs.h>`, `RECORD_DIALOGS`. *compiled*:
```c
#include "my_app_icons.h"   // generated from images/doc_10px.png via fap_icon_assets="images"

bool pick_file(FuriString* selected) {
    DialogsApp* dialogs = furi_record_open(RECORD_DIALOGS);
    DialogsFileBrowserOptions opts;
    dialog_file_browser_set_basic_options(&opts, ".txt", &I_doc_10px); // initializes ALL fields
    opts.base_path = EXT_PATH("my_app");  // Back key can't leave this folder
    opts.hide_ext = false;
    if(furi_string_empty(selected)) furi_string_set(selected, EXT_PATH("my_app")); // start dir
    bool picked = dialog_file_browser_show(dialogs, selected, selected, &opts);
    furi_record_close(RECORD_DIALOGS);
    return picked;  // true: `selected` holds the full real path
}
```
- Signature: `bool dialog_file_browser_show(DialogsApp*, FuriString* result_path, FuriString* preselected_path, const DialogsFileBrowserOptions*)`. Passing the same string for both arguments is the idiom: in, it is the start dir or the file to highlight; out, it is the selection. On cancel (Back at the base folder) it returns false and the selection is not written, though any `/data` or `/assets` alias in the string has already been expanded to the real path.
- **Always call `dialog_file_browser_set_basic_options()`** rather than filling the struct by hand. The defaults are `base_path=NULL`, `skip_assets=true`, `hide_dot_files=true`, `hide_ext=true`, no item callback, and the struct differs on Momentum (extra field).
- Extension filter: include the dot (`".ir"`). Use `"*"` (or `""`) for all files. Official firmware accepts several extensions separated by `|` (`".txt|.csv"`, verified in `file_browser_worker.c`). The match is a case-insensitive suffix.
- Icon: a 10x10 `const Icon*` or `NULL`. **Official and Unleashed SDKs export no firmware icons** (no `I_*` symbols in `api_symbols.csv`). Bundle your own PNG in the app's `images/` folder and include `<appid>_icons.h`. Momentum exports about 250 firmware icons, but using them makes the app non-portable.
- The call **blocks** until the user picks or cancels. Call it from the app thread, e.g. from a scene `on_enter` or a custom-event handler. Never call it from a ViewPort draw/input callback: those run in the GUI thread the dialog needs, so it deadlocks.
- Other dialogs: `dialog_message_alloc/set_header/set_text/set_buttons/show/free` for a simple blocking message box. `dialog_message_show` returns `DialogMessageButtonBack/Left/Center/Right`.

## Bundled read-only assets

Ship data files with the app (official `applications/examples/example_apps_assets/`):
1. Put them in a folder in the app dir, e.g. `files/levels/level1.txt`.
2. Add `fap_file_assets="files"` to `application.fam`.
3. Read them via `APP_ASSETS_PATH("levels/level1.txt")` (→ `/ext/apps_assets/<app>/levels/level1.txt`).

- At launch the loader compares a hash stored in the `.fap` with `/ext/apps_assets/<app>/.assets.signature`. If they differ or the signature is missing, it **deletes the folder and unpacks fresh**. Anything your app writes under `/assets` will be wiped on the next update. Write to `APP_DATA_PATH` instead.
- The unpack target is named after the `.fap` file name, the same as `/assets` resolution.
- `fap_icon_assets="images"` is a different feature: it compiles PNGs into `I_<name>` icons in `<appid>_icons.h`. Those are not files.

## Variant notes (Momentum / Unleashed)

Verified by diffing SDK headers and `api_symbols.csv` (official 1.5.1, mntm-012, unlshd-095). The storage service *sources* of Momentum and Unleashed were not available locally, so runtime-behavior notes such as rename = copy + delete are verified for official only.
- **Unleashed**: `storage.h`, `flipper_format.h`, stream headers and `dialogs.h` are identical to official. The same code works unchanged (all examples above compiled).
- **Momentum** adds, exported to apps:
  - `storage_common_rename_safe(storage, from, to)`: like rename, but returns `FSE_EXIST` instead of overwriting.
  - `storage_file_expand(file, size)` preallocates file space.
  - Virtual FAT image mount at `/mnt` (`MNT_PATH(x)`, `storage_virtual_init/format/mount/unmount/quit`).
  - `path_extract_ext_str(FuriString* path, FuriString* ext)`.
  - `dir_walk_set_recurse_filter(walk, const char** names, count)`.
  - `DialogsFileBrowserOptions.select_right` (select with the Right key; allows picking directories). It is initialized by `dialog_file_browser_set_basic_options()`.
  - Firmware icons (`assets_icons.h`).
  Using any of these makes the app Momentum-only. To keep one source tree, guard them with `#ifdef FW_ORIGIN_Momentum`. Each SDK's `sdk.opts` defines exactly one of `-DFW_ORIGIN_Official`, `-DFW_ORIGIN_Momentum` or `-DFW_ORIGIN_Unleashed` (verified in all three), and you still build once per firmware.
- `/int` → `/ext/.int`, `/data` → `/ext/apps_data/<app>`, `/assets` → `/ext/apps_assets/<app>`: these strings are present in all three firmware binaries.
