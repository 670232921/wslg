#include "config.h"
#include "xwayland/xwayland.h"
#include <stdlib.h>
#include <stdint.h>
#include <unistd.h>
#include <sys/stat.h>
#include <signal.h>
#include <pthread.h>
#include <fcntl.h>
#include <string.h>
#include <errno.h>

static struct weston_seat testseat;
struct weston_seat *weston_wm_pick_seat(struct weston_wm *wm) { return &testseat; }
void dump_property(FILE *fp, struct weston_wm *wm, xcb_atom_t property,
                   xcb_get_property_reply_t *reply) {}
const char *get_atom_name(xcb_connection_t *c, xcb_atom_t atom) {return "test";}
static int quiet(const char *fmt, va_list ap) {return 0;}
static const char *input;
static void *produce(void *data) {
	int fd = (intptr_t)data;
	int inf = open(input,O_RDONLY);
	char b[17321];
	ssize_t n;
	while((n=read(inf,b,sizeof b))>0) {
		for (int off=0; off<n;) {
			int k=write(fd,b+off,n-off);
			if(k<=0) goto done;
			off+=k;
		}
	}
done:	close(inf); close(fd); return NULL;
}
static void send_data(struct weston_data_source *src,const char *mime,int32_t fd) {
	if(strcmp(mime,*(char **)src->mime_types.data)) abort();
	fcntl(fd,F_SETFL,0);
	pthread_t p;
	if(pthread_create(&p,NULL,produce,(void*)(intptr_t)fd)) abort();
	pthread_detach(p);
}
static xcb_atom_t atom(xcb_connection_t *c,const char *name) {
	xcb_intern_atom_reply_t *a=xcb_intern_atom_reply(c,xcb_intern_atom(c,0,strlen(name),name),NULL);
	if(!a)abort();
	xcb_atom_t id=a->atom;free(a);return id;
}
static int pump(int fd,uint32_t flags,void*arg) {
	struct weston_wm *w=arg;
	xcb_generic_event_t *e;
	while((e=xcb_poll_for_event(w->conn))) {
		weston_wm_handle_selection_event(w,e); free(e);
	}
	xcb_flush(w->conn);
	return 0;
}
/* Start as an X11 requestor, then consume the Weston seat's offer in the
 * same way the RDP backend requests image/bmp. The output is binary. */
static int
export_selection(struct weston_wm *wm, const char *mime, int fd)
{
	struct weston_compositor compositor = {0};
	struct weston_xserver *srv = wm->server;
	xcb_connection_t *c = wm->conn;
	xcb_get_selection_owner_reply_t *reply;
	bool sent = false;

	compositor.wl_display = wl_display_create();
	srv->compositor = &compositor;
	testseat.compositor = &compositor;
	testseat.selection_data_source = NULL;
	wl_signal_init(&testseat.selection_signal);
	reply = xcb_get_selection_owner_reply(c,
		xcb_get_selection_owner(c, wm->atom.clipboard), NULL);
	if (!reply || !reply->owner)
		return 2;
	wm->selection_owner = reply->owner;
	free(reply);
	uint32_t flags = XCB_EVENT_MASK_PROPERTY_CHANGE;
	xcb_change_window_attributes(c, wm->selection_window, XCB_CW_EVENT_MASK, &flags);
	xcb_convert_selection(c, wm->selection_window, wm->atom.clipboard,
			      wm->atom.targets, wm->atom.wl_selection, XCB_CURRENT_TIME);
	xcb_flush(c);
	alarm(15);
	while (wl_event_loop_dispatch(srv->loop, 100) >= 0 && !xcb_connection_has_error(c)) {
		pump(fd, 0, wm);
		struct weston_data_source *s = testseat.selection_data_source;
		if (!s)
			continue;
		if (!sent) {
			char **name;
			int matches = 0;
			wl_array_for_each(name, &s->mime_types)
				matches += !strcmp(*name, mime);
			if (matches != 1)
				return 3;
			sent = true;
			s->send(s, mime, STDOUT_FILENO);
		}
		if (!wm->image_export && wm->data_source_fd < 0)
			return 0;
	}
	return 4;
}
int main(int argc,char **argv) {
	if(argc!=3) return 1;
	input=argv[1];
	signal(SIGPIPE,SIG_IGN);
	weston_log_set_handler(quiet,quiet);
	struct weston_wm wm={0};
	struct weston_xserver srv={0};
	struct weston_data_source source={0};
	char **m=wl_array_add(&source.mime_types,sizeof *m); *m=argv[2];
	source.send=send_data;
	testseat.selection_data_source=&source;
	srv.loop=wl_event_loop_create();wm.server=&srv;
	xcb_connection_t *c=wm.conn=xcb_connect(NULL,NULL);
	if(xcb_connection_has_error(c))return 2;
	wm.xfixes=xcb_get_extension_data(c,&xcb_xfixes_id);
	wm.screen=xcb_setup_roots_iterator(xcb_get_setup(c)).data;
	wm.selection_window=xcb_generate_id(c);
	xcb_create_window(c,0,wm.selection_window,wm.screen->root,0,0,1,1,0,
		XCB_WINDOW_CLASS_INPUT_OUTPUT,wm.screen->root_visual,0,NULL);
#define A(k,v) wm.atom.k=atom(c,v)
	A(targets,"TARGETS");A(timestamp,"TIMESTAMP");A(clipboard,"CLIPBOARD");
	A(image_bmp,"image/bmp");A(image_png,"image/png");A(utf8_string,"UTF8_STRING");
	A(text,"TEXT");A(incr,"INCR");A(clipboard_manager,"CLIPBOARD_MANAGER");
	A(wl_selection,"WL_SELECTION");
	int fd=xcb_get_file_descriptor(c);
	wl_event_loop_add_fd(srv.loop,fd,WL_EVENT_READABLE,pump,&wm);
	wm.data_source_fd = -1;
	if (!strcmp(input,"--export"))
		return export_selection(&wm, argv[2], fd);
	xcb_set_selection_owner(c,wm.selection_window,wm.atom.clipboard,XCB_CURRENT_TIME);
	xcb_flush(c);
	puts("ready");fflush(stdout);
	while(wl_event_loop_dispatch(srv.loop,1000)>=0 && !xcb_connection_has_error(c))
		pump(fd,0,&wm);
	return 0;
}
