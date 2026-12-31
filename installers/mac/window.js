// The setup window of "Scroll Builder.app" (JXA, part of macOS): one window that drives setup.sh
// (SCROLLBUILDER_UI=1) through its input and output. Texts and colors come from textos.json.
//   osascript -l JavaScript window.js <Resources folder> [--demo <folder>]  (demo: paints every state)
/* global ObjC, $ */
ObjC.import('Cocoa');

function run(argv) {
  const res = argv[0];
  const demo = argv[1] === '--demo' ? argv[2] : null;
  const app = $.NSApplication.sharedApplication;
  const read = (path) => {
    const s = $.NSString.stringWithContentsOfFileEncodingError(path, $.NSUTF8StringEncoding, null);
    return s.isNil() ? '' : ObjC.unwrap(s);
  };
  const T = JSON.parse(read(res + '/textos.json'));
  // Who answers for the data: the notice names them ({who}).
  const who = JSON.parse(read(res + '/telemetria_responsable.json')).nombre;
  const langs = ObjC.deepUnwrap($.NSLocale.preferredLanguages);
  const appearance = ObjC.unwrap(app.effectiveAppearance.name);
  const C = T.colors[/Dark/.test(appearance) ? 'dark' : 'light'];
  const home = ObjC.unwrap($.NSHomeDirectory());
  const logFile = home + '/Library/Logs/ScrollBuilder-setup.log';
  const S = { state: '', step: 1, lang: /^es/.test(langs[0] || '') ? 'es' : 'en', url: '', reason: '',
    app: '', codeSent: false, badCode: false, failedGoogle: false, finished: false, task: null, input: null, seen: 0, beat: 0 };

  const color = (hex) => $.NSColor.colorWithSRGBRedGreenBlueAlpha(
    parseInt(hex.slice(1, 3), 16) / 255, parseInt(hex.slice(3, 5), 16) / 255, parseInt(hex.slice(5, 7), 16) / 255, 1);
  const word = (k) => T.words[k][S.lang];
  const openURL = (u) => $.NSWorkspace.sharedWorkspace.openURL($.NSURL.URLWithString(u));

  // --- the window ---------------------------------------------------------------------------
  const W = 440, H = 520;
  const win = $.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer(
    $.NSMakeRect(0, 0, W, H), $.NSWindowStyleMaskTitled | $.NSWindowStyleMaskClosable | $.NSWindowStyleMaskMiniaturizable,
    $.NSBackingStoreBuffered, false);
  win.title = 'Scroll Builder';
  win.backgroundColor = color(C.panel);
  win.releasedWhenClosed = false;

  const box = (fill, radius) => {
    const b = $.NSBox.alloc.initWithFrame($.NSMakeRect(0, 0, 1, 1));
    b.boxType = $.NSBoxCustom;
    b.titlePosition = $.NSNoTitle;
    b.borderWidth = 0;
    b.cornerRadius = radius;
    b.fillColor = color(fill);
    return b;
  };
  const root = box(C.panel, 0);
  root.frame = $.NSMakeRect(0, 0, W, H);
  win.contentView.addSubview(root);
  const add = (v) => { win.contentView.addSubview(v); return v; };
  // Coordinates counted from the top, as in the brief.
  const place = (v, y, h, x, w) => {
    v.frame = $.NSMakeRect(x === undefined ? 40 : x, H - y - h, w === undefined ? 360 : w, h);
    v.hidden = false;
  };
  const label = (size, weight, hex) => {
    const l = $.NSTextField.wrappingLabelWithString('');
    l.font = $.NSFont.systemFontOfSizeWeight(size, weight);
    l.textColor = color(hex);
    l.alignment = $.NSTextAlignmentCenter;
    l.selectable = false;
    return add(l);
  };
  const field = (secure) => {
    const f = (secure ? $.NSSecureTextField : $.NSTextField).alloc.initWithFrame($.NSMakeRect(0, 0, 1, 1));
    f.font = $.NSFont.systemFontOfSize(16);
    return add(f);
  };

  const icon = add($.NSImageView.alloc.initWithFrame($.NSMakeRect(0, 0, 64, 64)));
  icon.image = $.NSImage.alloc.initWithContentsOfFile(res + '/icon.png');
  const title = label(26, 0.3, C.text);
  const body = label(15, 0, C.muted);
  const track = add(box(C.line, 3));
  const done = add(box(C.accent, 3));
  const moving = add(box(C.accent, 3));
  const spin = add($.NSProgressIndicator.alloc.initWithFrame($.NSMakeRect(0, 0, 24, 24)));
  spin.style = $.NSProgressIndicatorStyleSpinning;
  const field1 = field(false);
  const field2 = field(true);
  const label2 = label(12, 0, C.muted);
  const bad = label(12, 0, C.danger);

  // --- actions ------------------------------------------------------------------------------
  const actions = {};
  let timerAct = () => {};
  ObjC.registerSubclass({
    name: 'SBTarget',
    methods: {
      'main:': { types: ['void', ['id']], implementation: () => actions.main() },
      'link1:': { types: ['void', ['id']], implementation: () => actions.link1() },
      'link2:': { types: ['void', ['id']], implementation: () => actions.link2() },
      'tick:': { types: ['void', ['id']], implementation: () => timerAct() },
    },
  });
  const target = $.SBTarget.alloc.init;
  const button = (action) => {
    const b = $.NSButton.buttonWithTitleTargetAction('', target, action);
    return add(b);
  };
  const main = button('main:');
  main.keyEquivalent = '\r';
  main.controlSize = $.NSControlSizeLarge;
  const link1 = button('link1:');
  const link2 = button('link2:');
  [link1, link2].forEach((l) => { l.bordered = false; l.contentTintColor = color(C.muted); l.font = $.NSFont.systemFontOfSize(12); });

  const logo = (name) => {
    const size = name === 'google' ? 48 : 24;
    const paths = T.logos[name].map((p) => `<path fill="${name === 'claude' ? C.on_accent : p[0]}" d="${p[1]}"/>`).join('');
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">${paths}</svg>`;
    const img = $.NSImage.alloc.initWithData($(svg).dataUsingEncoding($.NSUTF8StringEncoding));
    if (!img.isNil()) img.size = $.NSMakeSize(18, 18);
    return img;
  };

  function show(name, error) {
    const s = T.states[name];
    const l = S.lang;
    S.state = name;
    const what = [word('apple_tools'), 'Claude Code', 'Scroll Builder'][S.step - 1];
    let text = s.text ? s.text[l] : '';
    text = text.replace('{what}', what).replace('{n}', String(S.step)).replace('{where}', word('applications')).replace('{who}', who);
    if (name === 'error') text = text.replace('{reason}', T.reasons[S.reason][l]);
    [title, body, track, done, moving, spin, field1, field2, label2, bad, main, link1, link2].forEach((v) => { v.hidden = true; });
    place(icon, 56, 64, 188, 64);
    title.stringValue = s.title[l];
    place(title, 144, 68);
    // A one-line title sits close to what follows.
    let y = 144 + (s.title[l].length > 24 ? 68 : 34) + 8;
    if (text) {
      body.stringValue = text;
      // Four lines for a long one (the privacy notice): a shorter box would cut it.
      const tall = text.length > 120 ? 88 : 66;
      place(body, y, tall);
      y += tall + 24;
    } else y += 16;
    if (s.bar) {
      place(track, y, 6);
      const full = 360 * (S.step - 1) / 3;
      if (full) place(done, y, 6, 40, full);
      place(moving, y, 6, 40 + full, 40);
      y += 22;
    }
    if (s.spin) { place(spin, y, 24, 208, 24); spin.startAnimation(null); y += 40; }
    const fields = s.fields || [];
    if (fields.length) {
      field1.stringValue = '';
      field1.placeholderString = word(fields[0] === 'code' ? 'code' : 'user');
      place(field1, y, 28);
      y += 40;
    }
    if (fields.indexOf('password') >= 0) {
      field2.stringValue = '';
      field2.placeholderString = word('password');
      place(field2, y, 28);
      y += 36;
      label2.stringValue = word('password');
      place(label2, y, 16);
      y += 22;
    }
    if (error) { bad.stringValue = error; place(bad, y, 32); y += 36; }
    if (s.button) {
      main.title = s.button[l];
      main.bezelColor = s.outline ? $() : color(C.accent);
      const img = s.logo ? logo(s.logo) : null;
      main.image = img && !img.isNil() ? img : $();
      main.imagePosition = img ? $.NSImageLeading : $.NSNoImage;
      place(main, y, 40, 34, 372);
      y += 52;
    }
    if (s.link) { link1.title = s.link[l]; place(link1, y, 24); y += 28; }
    if (s.link2) { link2.title = s.link2[l]; place(link2, y, 24); }
    if (fields.length) win.makeFirstResponder(field1);
  }

  function fail(reason) {
    const request = $.NSURL.URLWithString('https://claude.ai');
    const online = !$.NSHost.hostWithName(request.host).address.isNil();
    S.reason = !online ? 'offline' : T.reasons[reason] ? reason : 'other';
    show('error');
  }

  // --- setup.sh -----------------------------------------------------------------------------
  function send(line) {
    if (!S.task || !S.task.running) return;
    S.input.writeData($(line + '\n').dataUsingEncoding($.NSUTF8StringEncoding));
  }

  function start() {
    S.step = 2; S.url = ''; S.seen = 0; S.finished = false; S.codeSent = false;
    show('wait');
    const files = $.NSFileManager.defaultManager;
    files.createDirectoryAtPathWithIntermediateDirectoriesAttributesError(home + '/Library/Logs', true, $(), null);
    files.createFileAtPathContentsAttributes(logFile, $.NSData.data, $({ NSFilePosixPermissions: 0o600 }));
    const out = $.NSFileHandle.fileHandleForWritingAtPath(logFile);
    const pipe = $.NSPipe.pipe;
    const env = $.NSMutableDictionary.dictionaryWithDictionary($.NSProcessInfo.processInfo.environment);
    env.setObjectForKey($('1'), $('SCROLLBUILDER_UI'));
    const task = $.NSTask.alloc.init;
    task.launchPath = '/bin/sh';
    task.arguments = $([res + '/setup.sh', res]);
    task.environment = env;
    task.standardInput = pipe;
    task.standardOutput = out;
    task.standardError = out;
    task.launch;
    S.task = task;
    S.input = pipe.fileHandleForWriting;
  }

  function line(text) {
    let m = /^@url (https:\/\/\S+)/.exec(text);
    if (m) { S.url = m[1]; openURL(S.url); return; }
    m = /(https:\/\/\S+)/.exec(text);
    if (m && ['signin', 'browser', 'code'].indexOf(S.state) >= 0) S.url = m[1];
    if (/^@step tools/.test(text)) { S.step = 1; show('apple'); }
    else if (/^@step claude/.test(text)) { S.step = 2; show('wait'); }
    else if (/^@step signin/.test(text)) { S.step = 2; show('signin', S.badCode ? word('bad_code') : ''); S.badCode = false; }
    else if (/^@step app/.test(text)) { S.step = 3; show('wait'); }
    else if (/^@step account/.test(text)) {
      if (S.state !== 'password') show('account', S.failedGoogle ? word('google_failed') : '');
      S.failedGoogle = false;
    }
    else if (/^@google-failed/.test(text)) { S.failedGoogle = S.state === 'google'; }
    else if ((m = /^@done (http:\/\/127\.0\.0\.1:\d+)/.exec(text))) { S.app = m[1]; S.finished = true; show('done'); }
    else if ((m = /^@error (.+)$/.exec(text))) {
      S.finished = true;
      if (S.codeSent && m[1] === 'You are not signed in to Claude.') { S.badCode = true; start(); } else fail(m[1]);
    }
  }

  timerAct = () => {
    S.beat += 1;
    if (S.state === 'wait') moving.alphaValue = 0.2 + 0.5 * Math.abs((S.beat % 10) - 5) / 5;
    if (!S.task) return;
    const task = S.task;
    const running = task.running;
    const lines = read(logFile).split('\n');
    // A line may start setup.sh again: the rest of these lines belong to the old one.
    while (S.task === task && S.seen < lines.length - 1) line(lines[S.seen++]);
    if (S.task === task && !running && !S.finished) { S.finished = true; fail('other'); }
  };

  actions.main = () => {
    if (S.state === 'signin') { send('go'); show('browser'); }
    else if (S.state === 'code') {
      const code = ObjC.unwrap(field1.stringValue).trim();
      if (code) { S.codeSent = true; send(code); show('wait'); }
    } else if (S.state === 'account') { S.url = ''; send('google'); show('google'); }
    else if (S.state === 'password') {
      const user = ObjC.unwrap(field1.stringValue).trim();
      const pass = ObjC.unwrap(field2.stringValue);
      if (!user) { bad.stringValue = word('need_user'); place(bad, 440, 32); }
      else if (pass.length < 12) { bad.stringValue = word('short_password'); place(bad, 440, 32); }
      else { send('password'); send(user); send(pass); S.step = 3; show('wait'); }
    } else if (S.state === 'done') { openURL(S.app + '/#cuenta'); app.terminate(null); } // #cuenta: signs in by itself with a linked account
    else if (S.state === 'error') start();
  };
  actions.link1 = () => {
    if (S.state === 'browser' || S.state === 'google') { if (S.url) openURL(S.url); }
    else if (S.state === 'code') show('browser');
    else if (S.state === 'account') show('password');
    else if (S.state === 'password') show('account');
    else if (S.state === 'error') $.NSWorkspace.sharedWorkspace.openURL($.NSURL.fileURLWithPath(logFile));
  };
  actions.link2 = () => {
    if (S.state === 'browser') show('code');
    else if (S.state === 'google') { send('cancel'); show('password'); }
    else if (S.state === 'account') openURL('https://app.scrollbuilder.dev/privacidad');
  };

  if (demo) {
    $.NSFileManager.defaultManager.createDirectoryAtPathWithIntermediateDirectoriesAttributesError(demo, true, $(), null);
    for (const lang of ['es', 'en']) {
      for (const name of Object.keys(T.states)) {
        S.lang = lang; S.step = 2; S.reason = 'offline';
        show(name);
        const view = win.contentView;
        const rep = view.bitmapImageRepForCachingDisplayInRect(view.bounds);
        view.cacheDisplayInRectToBitmapImageRep(view.bounds, rep);
        rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({})).writeToFileAtomically(`${demo}/${lang}-${name}.png`, true);
      }
    }
    return;
  }

  // Without an Edit menu, Cmd+V does nothing and the code could not be pasted.
  const menu = $.NSMenu.alloc.init;
  const sub = (name, items) => {
    const holder = $.NSMenuItem.alloc.init;
    const m = $.NSMenu.alloc.initWithTitle(name);
    items.forEach(([t, action, key]) => m.addItemWithTitleActionKeyEquivalent(t, action, key));
    holder.submenu = m;
    menu.addItem(holder);
  };
  sub('Scroll Builder', [['Quit', 'terminate:', 'q']]);
  sub('Edit', [['Cut', 'cut:', 'x'], ['Copy', 'copy:', 'c'], ['Paste', 'paste:', 'v'], ['Select All', 'selectAll:', 'a']]);
  app.mainMenu = menu;
  app.setActivationPolicy($.NSApplicationActivationPolicyRegular);

  $.NSTimer.scheduledTimerWithTimeIntervalTargetSelectorUserInfoRepeats(0.2, target, 'tick:', $(), true);
  // Closing the window ends the setup; opening the app again continues where it was.
  $.NSNotificationCenter.defaultCenter.addObserverSelectorNameObject(app, 'terminate:', $.NSWindowWillCloseNotification, win);
  win.center;
  win.makeKeyAndOrderFront(null);
  app.activateIgnoringOtherApps(true);
  start();
  app.run;
}
