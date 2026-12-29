// Linux implementations of the Blood UI desktop ABI. Keep the unused stubs.
#define blood_ui_desktop_open_url stub_url
#define blood_ui_desktop_open_files stub_open
#define blood_ui_desktop_save_file stub_save
#define blood_ui_desktop_result_copy stub_copy
#define blood_ui_desktop_result_free stub_free
#define blood_ui_desktop_notify stub_notify
#include "desktop_stub.c"
#undef blood_ui_desktop_open_url
#undef blood_ui_desktop_open_files
#undef blood_ui_desktop_save_file
#undef blood_ui_desktop_result_copy
#undef blood_ui_desktop_result_free
#undef blood_ui_desktop_notify
#include "darwin/keychain_darwin.h"
#include <gtk/gtk.h>
#include <libsecret/secret.h>
#include <string.h>

static const SecretSchema schema = {
    "org.bloodmail.Session", SECRET_SCHEMA_NONE,
    {{"service", SECRET_SCHEMA_ATTRIBUTE_STRING}, {"account", SECRET_SCHEMA_ATTRIBUTE_STRING}, {NULL, 0}}
};

static char *text(const uint8_t *s, uint64_t n) {
    return s && n && n <= BLOOD_DESKTOP_MAX_INPUT_BYTES && g_utf8_validate((const char*)s,n,NULL)
        ? g_strndup((const char*)s,n) : NULL;
}

// Blood sends arbitrary bytes. Use the binary Secret Service API.
static GHashTable *keys(const uint8_t *s, uint64_t n, const uint8_t *a, uint64_t m) {
    g_autofree char *service=text(s,n), *account=text(a,m);
    if (!service || !account) return NULL;
    return secret_attributes_build(&schema,"service",service,"account",account,NULL);
}

int32_t blood_ui_desktop_cred_get(const uint8_t *s,uint64_t n,const uint8_t *a,uint64_t m,
                                  uint8_t *out,uint64_t cap,uint64_t *len) {
    *len=0;
    g_autoptr(GHashTable) attrs=keys(s,n,a,m);
    if (!attrs) return BLOOD_UI_CRED_ERR_INVALID_KEY;
    g_autoptr(GError) error=NULL;
    g_autoptr(SecretValue) value=secret_password_lookupv_binary_sync(&schema,attrs,NULL,&error);
    if (!value) return error ? BLOOD_UI_CRED_ERR_FAILED : BLOOD_UI_CRED_ERR_NOT_FOUND;
    gsize size=0;
    const char *bytes=secret_value_get(value,&size);
    *len=size;
    if (!out || size>cap) return BLOOD_UI_CRED_ERR_BUFFER_TOO_SMALL;
    memcpy(out,bytes,size);
    return 0;
}

int32_t blood_ui_desktop_cred_set(const uint8_t *s,uint64_t n,const uint8_t *a,uint64_t m,
                                  const uint8_t *secret,uint64_t len) {
    g_autoptr(GHashTable) attrs=keys(s,n,a,m);
    if (!attrs) return BLOOD_UI_CRED_ERR_INVALID_KEY;
    if (!secret || !len || len>BLOOD_UI_CRED_MAX_SECRET_BYTES) return BLOOD_UI_CRED_ERR_INVALID_SECRET;
    g_autoptr(SecretValue) value=secret_value_new((const char*)secret,len,"application/octet-stream");
    return secret_password_storev_binary_sync(&schema,attrs,SECRET_COLLECTION_DEFAULT,
        "Blood Mail session",value,NULL,NULL) ? 0 : BLOOD_UI_CRED_ERR_FAILED;
}

int32_t blood_ui_desktop_cred_delete(const uint8_t *s,uint64_t n,const uint8_t *a,uint64_t m) {
    g_autoptr(GHashTable) attrs=keys(s,n,a,m);
    if (!attrs) return BLOOD_UI_CRED_ERR_INVALID_KEY;
    g_autoptr(GError) error=NULL;
    if (secret_password_clearv_sync(&schema,attrs,NULL,&error)) return 0;
    return error ? BLOOD_UI_CRED_ERR_FAILED : BLOOD_UI_CRED_ERR_NOT_FOUND;
}

int32_t blood_ui_desktop_open_url(const uint8_t *url,uint64_t n) {
    g_autofree char *uri=text(url,n);
    if (!uri || !(g_str_has_prefix(uri,"https://") || g_str_has_prefix(uri,"http://")))
        return BLOOD_DESKTOP_ERR_INVALID_URL;
    return g_app_info_launch_default_for_uri(uri,NULL,NULL) ? 0 : BLOOD_DESKTOP_ERR_FAILED;
}

static int32_t choose(const uint8_t *title,uint64_t n,const uint8_t *dir,uint64_t dlen,
                      const uint8_t *name,uint64_t namelen,uint32_t flags,bool save,
                      uint64_t *token,uint64_t *len) {
    *token=*len=0;
    if (!gtk_init_check(NULL,NULL)) return BLOOD_DESKTOP_ERR_FAILED;
    g_autofree char *caption=text(title,n), *folder=text(dir,dlen), *filename=text(name,namelen);
    GtkFileChooserNative *dialog=gtk_file_chooser_native_new(caption,NULL,
        save ? GTK_FILE_CHOOSER_ACTION_SAVE : GTK_FILE_CHOOSER_ACTION_OPEN,NULL,NULL);
    GtkFileChooser *chooser=GTK_FILE_CHOOSER(dialog);
    if (folder && g_path_is_absolute(folder)) gtk_file_chooser_set_current_folder(chooser,folder);
    if (save) {
        if (filename && !strchr(filename,'/')) gtk_file_chooser_set_current_name(chooser,filename);
        gtk_file_chooser_set_do_overwrite_confirmation(chooser,TRUE);
    } else gtk_file_chooser_set_select_multiple(chooser,!!(flags&BLOOD_DESKTOP_OPEN_MULTI));
    int status=BLOOD_DESKTOP_CANCELLED;
    if (gtk_native_dialog_run(GTK_NATIVE_DIALOG(dialog))==GTK_RESPONSE_ACCEPT) {
        GSList *paths=gtk_file_chooser_get_filenames(chooser);
        GString *result=g_string_new(NULL);
        for (GSList *it=paths;it;it=it->next) {
            if (result->len) g_string_append_c(result,0);
            g_string_append(result,it->data);
        }
        g_slist_free_full(paths,g_free);
        if (result->len && result->len<=BLOOD_DESKTOP_MAX_RESULT_BYTES) {
            *len=result->len; *token=(uintptr_t)result; status=0;
        } else {g_string_free(result,TRUE); status=BLOOD_DESKTOP_ERR_FAILED;}
    }
    g_object_unref(dialog);
    return status;
}

int32_t blood_ui_desktop_open_files(const uint8_t *t,uint64_t n,const uint8_t *p,uint64_t pn,
    const uint8_t *d,uint64_t dn,const uint8_t *e,uint64_t en,uint32_t flags,uint64_t *tok,uint64_t *len) {
    return choose(t,n,d,dn,NULL,0,flags,false,tok,len);
}
int32_t blood_ui_desktop_save_file(const uint8_t *t,uint64_t n,const uint8_t *p,uint64_t pn,
    const uint8_t *d,uint64_t dn,const uint8_t *name,uint64_t size,const uint8_t *e,uint64_t en,
    uint64_t *tok,uint64_t *len) {
    return choose(t,n,d,dn,name,size,0,true,tok,len);
}
uint64_t blood_ui_desktop_result_copy(uint64_t token,uint8_t *out,uint64_t cap) {
    if (!token || !out) return 0;
    GString *buf=(GString*)(uintptr_t)token;
    if (cap<buf->len) return 0;
    memcpy(out,buf->str,buf->len);
    return buf->len;
}
void blood_ui_desktop_result_free(uint64_t token) {if (token) g_string_free((GString*)(uintptr_t)token,TRUE);}

int32_t blood_ui_desktop_notify(const uint8_t *t,uint64_t n,const uint8_t *b,uint64_t bn,
    uint32_t has_sub,const uint8_t *sub,uint64_t sn,uint32_t has_id,const uint8_t *id,uint64_t in) {
    g_autofree char *title=text(t,n), *body=text(b,bn);
    if (!title) return BLOOD_DESKTOP_ERR_INVALID_ARG;
    g_autoptr(GDBusConnection) bus=g_bus_get_sync(G_BUS_TYPE_SESSION,NULL,NULL);
    if (!bus) return BLOOD_DESKTOP_ERR_FAILED;
    g_autofree char *escaped=g_markup_escape_text(body ? body : "",-1);
    g_dbus_connection_call(bus,"org.freedesktop.Notifications","/org/freedesktop/Notifications",
        "org.freedesktop.Notifications","Notify",g_variant_new("(susssasa{sv}i)","Blood Mail",
        0U,"mail-unread",title,escaped,NULL,NULL,-1),NULL,G_DBUS_CALL_FLAGS_NONE,2000,NULL,NULL,NULL);
    return 0;
}
