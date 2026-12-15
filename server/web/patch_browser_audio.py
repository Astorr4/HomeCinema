"""Connect direct TorrServer playback to the browser audio decoder and track menu."""

import re


OLD_ATTACH = "window.homecinemaBrowserAudio.attach(data, video);"
ATTACH = """window.homecinemaBrowserAudio.attach(data, video, {
                keepNative: Boolean(data.voiceovers),
                languageName: function (code) { return languageName(code, Lang.translate, code); },
                trackText: function (value) { return escapeHtml(value).replace(/[{]/g, '&#123;').replace(/[$]/g, '&#36;'); },
                externalActive: AudioSync.active,
                releaseExternal: AudioExternal.releaseTrack,
                showTracks: function (tracks) {
                  if (work === data && PlayerVideo.video() === video) {
                    PlayerVideo.listener.send('tracks', { tracks: tracks });
                  }
                }
              });"""


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r}")
    return source.replace(old, new, 1)


def upgrade(source, version):
    """Upgrade an existing bundle that already loads browser audio."""
    source = replace_once(source, OLD_ATTACH, ATTACH)
    source = replace_once(source, """    audio.src = url;
    video$1.muted = true;""", """    audio.src = url;
    if (window.homecinemaBrowserAudio) window.homecinemaBrowserAudio.setExternal(true);
    video$1.muted = true;""")
    source = replace_once(source, """      video$1.muted = false;
      video$1 = null;""", """      video$1.muted = false;
      video$1 = null;
      if (window.homecinemaBrowserAudio) window.homecinemaBrowserAudio.setExternal(false);""")
    source = replace_once(source, """    init: init$T,
    isActive: isActive
  };""", """    init: init$T,
    isActive: isActive,
    releaseTrack: function () { if (AudioSync.active()) release(); }
  };""")
    source, count = re.subn(r"(?<=/homecinema-browser-audio\.js\?v=)[\da-f]+", version, source)
    if count != 1:
        raise ValueError("Expected one browser audio script revision")
    return source


def patch(source, version):
    anchor = """    console.log('Player', 'start play');
    console.log('Player', 'item url', data.url);"""
    marker = """        listener$7.send('ready', data);
      });
    };

    if (launch_player) data.launch_player = launch_player;"""
    if source.count(anchor) != 1 or source.count(marker) != 1:
        raise ValueError("Expected one direct player start and ready event")
    source = source.replace(marker, """        listener$7.send('ready', data);
        if (data.torrent_hash && typeof data.url === 'string' &&
            data.url.indexOf(window.location.origin + '/torrserver/stream/') === 0 &&
            window.WebAssembly && (window.AudioContext || window.webkitAudioContext)) {
          var video = PlayerVideo.video();
          var attach = function () {
            if (work === data && PlayerVideo.video() === video && window.homecinemaBrowserAudio) {
              window.homecinemaBrowserAudio.attach(data, video);
            }
          };
          if (window.homecinemaBrowserAudio) attach();else {
            var script = document.getElementById('homecinema-browser-audio');
            if (!script) {
              script = document.createElement('script');
              script.id = 'homecinema-browser-audio';
              script.src = '/homecinema-browser-audio.js?v=__VERSION__';
              script.addEventListener('error', function () { script.remove(); });
              document.head.appendChild(script);
            }
            script.addEventListener('load', attach, { once: true });
          }
        }
      });
    };

    if (launch_player) data.launch_player = launch_player;""".replace("__VERSION__", version), 1)
    return upgrade(source, version)
