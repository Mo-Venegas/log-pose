"""Settings. Defaults live here; `config.json` next to this file overrides them (copy config.example.json),
and environment variables named LPS_<SETTING> (for example LPS_PORT=8801) override both.

Nothing personal belongs in this file: addresses, names and folders go in your own config.json,
which git ignores.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULTS = {
    "app_name": "Log Pose Studio",      # shown in the header and the browser tab (a placeholder name)
    "host": "127.0.0.1",                # 0.0.0.0 to reach it from other devices on your network
    "port": 8701,
    "data_dir": "data",                 # database and captures; relative paths are inside this folder
    "exports_dir": "exports",
    # Who may change things. Anyone else gets a read-only view: no rating, no Projects, no exports.
    "trusted_networks": ["127.0.0.0/8", "::1/128"],
    # A reverse proxy's own address range: requests from there are judged by its X-Real-IP header.
    "proxy_networks": [],
    "worker": True,                     # the background capture worker; false only for tests
    "harvest": True,                    # false = demo mode: no galleries are read, only the built-in sample pages
    "buffer": 150,                      # unrated designs to keep ready; capturing pauses above this
    "max_captured": 5000,
    "contact": "",                      # optional URL or email added to the fetcher's User-Agent, for site owners
    "timezone": "",                     # e.g. "Europe/Berlin"; empty = the system's (captures use UTC then)
    "theme_toggle": True,               # the light/dark button in the header (key T)
}


def _load():
    cfg = dict(DEFAULTS)
    path = os.environ.get("LPS_CONFIG") or os.path.join(HERE, "config.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    for k, v in DEFAULTS.items():
        env = os.environ.get("LPS_" + k.upper())
        if env is None:
            continue
        if isinstance(v, bool):
            cfg[k] = env.lower() in ("1", "true", "yes", "on")
        elif isinstance(v, int):
            cfg[k] = int(env)
        elif isinstance(v, list):
            cfg[k] = [x.strip() for x in env.split(",") if x.strip()]
        else:
            cfg[k] = env
    for k in ("data_dir", "exports_dir"):
        if not os.path.isabs(cfg[k]):
            cfg[k] = os.path.join(HERE, cfg[k])
    return cfg


CFG = _load()
