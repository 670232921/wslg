/* Query only explicitly allowed core X11 root grabs. One short-lived connection
 * isolates Xlib error handlers and makes X server loss harmless to the tray.
 * No keyboard event subscription, IPC listener, or access to application text. */
#include <X11/Xlib.h>
#include <X11/XKBlib.h>
#include <X11/keysym.h>
#include <X11/Xproto.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Stable XTEST ABI. Only the runtime library is required. */
extern Bool XTestQueryExtension(Display *, int *, int *, int *, int *);
extern int XTestFakeKeyEvent(Display *, unsigned int, Bool, unsigned long);

typedef struct {
    KeyCode code;
    unsigned int mods;
} Chord;

static unsigned long probe_serial;
static int taken, failed;

static int xerror(Display *d, XErrorEvent *e)
{
    (void)d;
    if (e->serial == probe_serial && e->request_code == X_GrabKey &&
        e->error_code == BadAccess)
        taken = 1;
    else
        failed = 1;
    return 0;
}

/* The host sends canonical strings. Never let an unknown code turn into
 * AnyKey, or a modifier into AnyModifier. */
static Chord parse(Display *d, const char *s)
{
    unsigned int mods = 0;
    KeySym sym = NoSymbol;
    if (!strncmp(s, "Ctrl+", 5)) { mods |= ControlMask; s += 5; }
    if (!strncmp(s, "Alt+", 4)) { mods |= Mod1Mask; s += 4; }
    if (!strncmp(s, "Shift+", 6)) { mods |= ShiftMask; s += 6; }
    if (s[0] == 'F' && s[1] >= '1' && s[1] <= '9' && strlen(s) <= 3) {
        char *end;
        long f = strtol(s + 1, &end, 10);
        if (*end == '\0' && f <= 24 && f != 12) sym = XK_F1 + f - 1;
    } else if (mods && *s && !s[1]) {
        if (*s >= 'A' && *s <= 'Z') sym = XK_a + (*s - 'A');
        if (*s >= '0' && *s <= '9') sym = XK_0 + (*s - '0');
    }
    if (sym == NoSymbol) return (Chord){0};
    return (Chord){XKeysymToKeycode(d, sym), mods};
}

/* X11 has no list of passive grabs. BadAccess on this exact request means
 * another client owns it. UngrabKey only affects our own connection. */
static int occupied(Display *d, Chord k)
{
    taken = 0;
    probe_serial = NextRequest(d);
    XGrabKey(d, k.code, k.mods, DefaultRootWindow(d), False, GrabModeAsync, GrabModeAsync);
    XUngrabKey(d, k.code, k.mods, DefaultRootWindow(d));
    XSync(d, False);
    return taken && !failed;
}

static int activate(Display *d, Chord k)
{
    const unsigned int bits[] = {ControlMask, Mod1Mask, ShiftMask};
    const KeySym syms[] = {XK_Control_L, XK_Alt_L, XK_Shift_L};
    KeyCode modifiers[3];
    Window previous, root = DefaultRootWindow(d);
    int revert, n = 0, ok = 0;
    XkbStateRec state;
    XSetWindowAttributes attrs = {.override_redirect = True};
    Window sink = XCreateWindow(d, root, 0, 0, 1, 1, 0, 0, InputOnly, CopyFromParent,
                                CWOverrideRedirect, &attrs);
    XMapWindow(d, sink);
    XSync(d, False);
    if (failed) return 0;

    /* Keep the binding check and dispatch together. No I/O outside this
     * display while the server is grabbed. The parent enforces a timeout. */
    XGrabServer(d);
    if (XkbGetState(d, XkbUseCoreKbd, &state) != Success) goto done;
    if (state.mods & ~(k.mods | LockMask | Mod2Mask | Mod5Mask)) goto done;
    for (int i = 0; i < 3; i++) {
        if (!(k.mods & bits[i]) || (state.mods & bits[i])) continue;
        KeyCode code = XKeysymToKeycode(d, syms[i]);
        if (!code || !(XkbKeysymToModifiers(d, syms[i]) & bits[i])) goto done;
        modifiers[n++] = code;
    }
    k.mods |= state.mods;
    if (!occupied(d, k)) goto done;
    /* Don't send input into an active menu, lock screen or keyboard grab. */
    if (XGrabKeyboard(d, sink, False, GrabModeAsync, GrabModeAsync, CurrentTime)
        != GrabSuccess) goto done;
    XUngrabKeyboard(d, CurrentTime);
    XGetInputFocus(d, &previous, &revert);
    /* WSLg often has None as the X focus while a Windows app is active.
     * The private input-only child provides a path through the root grab. */
    XSetInputFocus(d, sink, RevertToNone, CurrentTime);
    XSync(d, False);
    if (!failed) {
        for (int i = 0; i < n; ++i)
            XTestFakeKeyEvent(d, modifiers[i], True, CurrentTime);
        XTestFakeKeyEvent(d, k.code, True, CurrentTime);
        XTestFakeKeyEvent(d, k.code, False, CurrentTime);
        while (n) XTestFakeKeyEvent(d, modifiers[--n], False, CurrentTime);
        XSync(d, False);
        ok = !failed;
    }
    XSetInputFocus(d, previous, revert, CurrentTime);
done:
    XUngrabServer(d);
    XDestroyWindow(d, sink);
    XSync(d, False);
    return ok && !failed;
}

int main(int argc, char **argv)
{
    if (argc < 3 || argc > 34) return 2;
    int fire = !strcmp(argv[1], "activate");
    if (fire ? argc != 3 : strcmp(argv[1], "probe") != 0) return 2;
    Display *d = XOpenDisplay(NULL);
    if (!d) return 2;
    XSetErrorHandler(xerror);
    int ev, err, major, minor;
    if (!XTestQueryExtension(d, &ev, &err, &major, &minor)) return 2;
    int result = 0;
    for (int i = 2; i < argc; ++i) {
        Chord k = parse(d, argv[i]);
        if (fire) result = k.code && activate(d, k) ? 0 : 1;
        else if (k.code && occupied(d, k)) puts(argv[i]);
    }
    XCloseDisplay(d);
    return failed ? 2 : result;
}
