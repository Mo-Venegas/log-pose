#!/usr/bin/env python3
"""Generate the "spot the slop" set: pages made the way an unguided AI tends to make them.

The tells are on purpose (see ../../design/DIRECTION.md "Avoid"): Inter / Poppins / system fonts,
purple-indigo gradients, gradient hero text, everything centred, emoji icons in circles, rows of
identical stat tiles, glassmorphism, "Trusted by 10,000+ teams", three-tier pricing with a glowing
middle card. Ten prompt families x 4 variations, seeded so a rerun gives the same set.
Run: python3 slop/generate.py   (writes slop/pages/*.html and slop/pages/index.json)
To refresh the set later, bump SEED and add families; captured pages keep their files.
"""
import html, json, os, random

SEED = 20261108
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "pages")
E = html.escape

FONTS = [("Inter", "Inter:wght@400;500;600;700;800"), ("Poppins", "Poppins:wght@400;500;600;700"),
         ("Plus Jakarta Sans", "Plus+Jakarta+Sans:wght@400;600;800"), ("system-ui", None), ("DM Sans", "DM+Sans:wght@400;500;700")]
ACCENTS = [("#6366f1", "#a855f7"), ("#7c3aed", "#ec4899"), ("#4f46e5", "#06b6d4"), ("#8b5cf6", "#6366f1"),
           ("#3b82f6", "#8b5cf6"), ("#a855f7", "#f43f5e")]
PRE = ["Nex", "Flow", "Syn", "Lum", "Vert", "Quan", "Zen", "Ori", "Astra", "Nova", "Pulse", "Hyper", "Cogni", "Velo", "Opti", "Kine"]
SUF = ["ora", "ly", "io", "ify", "ex", "iq", "ai", "able", "flow", "base", "hub", "wave", "sync", "mind"]
TLD = [".ai", ".io", ".app", ".co", ".so"]
EMOJI = ["⚡", "🚀", "✨", "🧠", "🔒", "📊", "🎯", "💡", "🔗", "⚙️", "🌐", "📈", "🤖", "💬", "🛡️", "⏱️"]
FEATS = [("Lightning fast", "Built for speed so your team can move faster than ever before."),
         ("AI-powered insights", "Unlock actionable insights with our cutting-edge machine learning."),
         ("Enterprise-grade security", "Your data is protected with bank-level encryption."),
         ("Seamless integrations", "Connect with 100+ tools you already love in just a few clicks."),
         ("Real-time collaboration", "Work together seamlessly, wherever your team is."),
         ("Smart automation", "Automate repetitive tasks and focus on what truly matters."),
         ("Advanced analytics", "Track every metric that matters with beautiful dashboards."),
         ("24/7 support", "Our dedicated team is always here to help you succeed.")]
STATS = [("10x", "Faster workflows"), ("99.9%", "Uptime guaranteed"), ("50K+", "Happy users"), ("4.9★", "Average rating"),
         ("2M+", "Tasks automated"), ("150+", "Countries"), ("$12M", "Saved for customers"), ("<50ms", "Response time")]
PEOPLE = [("Sarah Chen", "Head of Product, Acmecorp"), ("Marcus Johnson", "CTO, Brightline"), ("Priya Patel", "Founder, Loomly"),
          ("David Kim", "VP Engineering, Stackwise"), ("Emily Rodriguez", "Marketing Lead, Northstar")]
QUOTES = ["This tool completely transformed how our team works. I can't imagine going back!",
          "Game-changer. We saw a 3x increase in productivity within the first month.",
          "The best investment we've made this year. Simple, powerful, and beautiful.",
          "Finally, a solution that just works. Our whole team loves it."]
LOGOS = ["Acmecorp", "Globex", "Initech", "Umbrella", "Hooli", "Stark", "Wayne", "Vandelay"]
TAGS = {"ai-startup": ["Supercharge your workflow with AI", "The future of productivity is here", "Work smarter, not harder"],
        "saas": ["All-in-one platform for modern teams", "Ship faster with confidence", "Everything you need to grow"],
        "fintech": ["The future of finance is here", "Banking reimagined for everyone", "Invest smarter with AI"],
        "course": ["Learn the skills of tomorrow, today", "Master AI in 30 days", "Unlock your full potential"],
        "mobile": ["Your life, organized", "The only app you'll ever need", "Stay on top of everything"]}


def name(r):
    n = r.choice(PRE) + r.choice(SUF)
    return n, n.lower() + r.choice(TLD)


def head(title, font, accent, dark):
    f, spec = font
    link = f'<link href="https://fonts.googleapis.com/css2?family={spec}&display=swap" rel="stylesheet">' if spec else ""
    a1, a2 = accent
    bg, fg, card, mute, line = (("#0b0b14", "#f5f5ff", "rgba(255,255,255,.06)", "#a1a1b5", "rgba(255,255,255,.1)") if dark
                                else ("#ffffff", "#0f172a", "#ffffff", "#64748b", "#e2e8f0"))
    fam = "system-ui, -apple-system, sans-serif" if f == "system-ui" else f"'{f}', sans-serif"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>{link}<style>
*{{box-sizing:border-box;margin:0;padding:0}} body{{font-family:{fam};background:{bg};color:{fg};line-height:1.6}}
a{{color:inherit;text-decoration:none}} .wrap{{max-width:1180px;margin:0 auto;padding:0 24px}}
.grad{{background:linear-gradient(135deg,{a1},{a2});-webkit-background-clip:text;background-clip:text;color:transparent}}
.btn{{display:inline-block;padding:14px 28px;border-radius:12px;font-weight:600;background:linear-gradient(135deg,{a1},{a2});color:#fff;box-shadow:0 10px 30px -10px {a1}}}
.btn2{{display:inline-block;padding:14px 28px;border-radius:12px;font-weight:600;border:1px solid {line};background:{card}}}
.card{{background:{card};border:1px solid {line};border-radius:20px;padding:28px;box-shadow:0 4px 24px rgba(15,23,42,.06)}}
.glass{{background:rgba(255,255,255,.08);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,.18);border-radius:24px}}
.ic{{width:52px;height:52px;border-radius:50%;display:grid;place-items:center;font-size:24px;background:linear-gradient(135deg,{a1}22,{a2}33);margin:0 auto 16px}}
.mute{{color:{mute}}} .center{{text-align:center}} section{{padding:96px 0}}
h1{{font-size:64px;line-height:1.08;font-weight:800;letter-spacing:-1.5px}} h2{{font-size:42px;font-weight:800;letter-spacing:-1px;margin-bottom:14px}}
h3{{font-size:20px;font-weight:700;margin-bottom:8px}} .badge{{display:inline-block;padding:6px 14px;border-radius:999px;font-size:14px;background:{a1}1f;color:{a1};font-weight:600;margin-bottom:24px}}
.g3{{display:grid;grid-template-columns:repeat(3,1fr);gap:24px}} .g4{{display:grid;grid-template-columns:repeat(4,1fr);gap:24px}}
nav{{display:flex;align-items:center;justify-content:space-between;padding:22px 0}} nav .links{{display:flex;gap:32px}} .logo{{font-weight:800;font-size:22px;display:flex;gap:8px;align-items:center}}
.blob{{position:absolute;width:520px;height:520px;border-radius:50%;filter:blur(110px);opacity:.35;background:linear-gradient(135deg,{a1},{a2});z-index:-1}}
footer{{border-top:1px solid {line};padding:56px 0 40px}} input{{font:inherit;padding:14px 18px;border-radius:12px;border:1px solid {line};background:{card};color:{fg};min-width:280px}}
@media(max-width:820px){{h1{{font-size:40px}} .g3,.g4{{grid-template-columns:1fr}} nav .links{{display:none}} section{{padding:64px 0}} h2{{font-size:30px}}}}
</style></head><body>"""


def nav(r, brand, links=("Features", "Pricing", "About", "Blog")):
    return (f'<div class="wrap"><nav><div class="logo"><span>{r.choice(["✦", "◆", "⚡", "✨", "🔮"])}</span>{E(brand)}</div>'
            f'<div class="links mute">{"".join(f"<a>{l}</a>" for l in links)}</div><a class="btn" style="padding:10px 20px">Get Started</a></nav></div>')


def hero(r, brand, tag, sub):
    return (f'<section class="center" style="position:relative;overflow:hidden"><div class="blob" style="top:-200px;left:30%"></div><div class="wrap">'
            f'<span class="badge">✨ Introducing {E(brand)} 2.0</span><h1>{E(tag.rsplit(" ", 2)[0])} <span class="grad">{E(" ".join(tag.split()[-2:]))}</span></h1>'
            f'<p class="mute" style="font-size:20px;max-width:640px;margin:24px auto 36px">{E(sub)}</p>'
            f'<a class="btn">Start for free →</a> &nbsp; <a class="btn2">Watch demo</a>'
            f'<p class="mute" style="margin-top:18px;font-size:14px">No credit card required · Free 14-day trial</p>{mock(r)}</div></section>')


def mock(r):
    bars = "".join(f'<div style="height:{r.randint(30, 140)}px;flex:1;border-radius:8px 8px 0 0;background:linear-gradient(180deg,#a855f7,#6366f1);opacity:{r.uniform(.5, 1):.2f}"></div>' for _ in range(12))
    return (f'<div class="glass" style="margin:64px auto 0;max-width:960px;padding:24px;text-align:left"><div style="display:flex;gap:8px;margin-bottom:18px">'
            f'<i style="width:12px;height:12px;border-radius:50%;background:#f87171"></i><i style="width:12px;height:12px;border-radius:50%;background:#fbbf24"></i>'
            f'<i style="width:12px;height:12px;border-radius:50%;background:#34d399"></i></div><div class="g3" style="margin-bottom:18px">'
            + "".join(f'<div class="card" style="padding:18px"><div class="mute" style="font-size:13px">{l}</div><div style="font-size:28px;font-weight:800">{v}</div><div style="color:#22c55e;font-size:13px">↑ {r.randint(3, 40)}%</div></div>'
                      for v, l in r.sample(STATS, 3))
            + f'</div><div style="display:flex;align-items:flex-end;gap:10px;height:150px">{bars}</div></div>')


def logos(r):
    return (f'<section style="padding:40px 0" class="center"><div class="wrap"><p class="mute" style="font-size:14px;letter-spacing:2px;text-transform:uppercase">Trusted by 10,000+ teams worldwide</p>'
            f'<div style="display:flex;justify-content:center;gap:56px;margin-top:24px;flex-wrap:wrap;opacity:.5;font-weight:800;font-size:22px">{"".join(f"<span>{l}</span>" for l in r.sample(LOGOS, 6))}</div></div></section>')


def features(r, n=6):
    return (f'<section class="center"><div class="wrap"><span class="badge">Features</span><h2>Everything you need to <span class="grad">succeed</span></h2>'
            f'<p class="mute" style="max-width:560px;margin:0 auto 56px">Powerful features designed to help you work smarter and achieve more.</p><div class="g3">'
            + "".join(f'<div class="card"><div class="ic">{e}</div><h3>{t}</h3><p class="mute">{d}</p></div>' for (t, d), e in zip(r.sample(FEATS, n), r.sample(EMOJI, n)))
            + "</div></div></section>")


def stats(r):
    return ('<section style="padding:48px 0"><div class="wrap"><div class="g4">'
            + "".join(f'<div class="card center"><div class="grad" style="font-size:44px;font-weight:800">{v}</div><div class="mute">{l}</div></div>' for v, l in r.sample(STATS, 4))
            + "</div></div></section>")


def testimonials(r):
    return ('<section class="center"><div class="wrap"><h2>Loved by <span class="grad">thousands</span></h2><p class="mute" style="margin-bottom:48px">Don\'t just take our word for it.</p><div class="g3">'
            + "".join(f'<div class="card" style="text-align:left"><div style="color:#fbbf24;margin-bottom:12px">★★★★★</div><p>"{q}"</p><div style="display:flex;gap:12px;align-items:center;margin-top:20px">'
                      f'<div class="ic" style="margin:0;width:44px;height:44px;font-size:16px;font-weight:700">{p[0][0]}{p[0].split()[1][0]}</div><div><b>{p[0]}</b><div class="mute" style="font-size:14px">{p[1]}</div></div></div></div>'
                      for p, q in zip(r.sample(PEOPLE, 3), r.sample(QUOTES, 3)))
            + "</div></div></section>")


def pricing(r, standalone=False):
    tiers = [("Starter", "$0", ["Up to 3 projects", "Basic analytics", "Community support"]),
             ("Pro", f"${r.choice([19, 29, 49])}", ["Unlimited projects", "Advanced analytics", "Priority support", "AI features"]),
             ("Enterprise", "Custom", ["Everything in Pro", "SSO & SAML", "Dedicated manager", "Custom integrations"])]
    cards = ""
    for i, (t, p, fs) in enumerate(tiers):
        hot = i == 1
        style = 'style="border:2px solid #8b5cf6;transform:scale(1.05);box-shadow:0 20px 60px -15px #8b5cf6"' if hot else ""
        cards += (f'<div class="card" {style}>{"<span class=badge>Most Popular 🔥</span>" if hot else ""}<h3>{t}</h3><div style="font-size:48px;font-weight:800">{p}<span class="mute" style="font-size:16px">{"/mo" if p.startswith("$") else ""}</span></div>'
                  f'<ul style="list-style:none;margin:24px 0;text-align:left">{"".join(f"<li style=margin:10px 0>✅ {x}</li>" for x in fs)}</ul><a class="{"btn" if hot else "btn2"}" style="width:100%;text-align:center">Get started</a></div>')
    return (f'<section class="center"><div class="wrap">{"<span class=badge>Pricing</span>" if not standalone else ""}<h2>Simple, <span class="grad">transparent</span> pricing</h2>'
            f'<p class="mute" style="margin-bottom:56px">Choose the plan that\'s right for you. No hidden fees.</p><div class="g3" style="align-items:center">{cards}</div></div></section>')


def faq():
    qs = ["How does the free trial work?", "Can I cancel anytime?", "Is my data secure?", "Do you offer discounts for startups?"]
    return ('<section class="center"><div class="wrap" style="max-width:760px"><h2>Frequently asked <span class="grad">questions</span></h2>'
            + "".join(f'<div class="card" style="text-align:left;margin-top:16px;display:flex;justify-content:space-between"><b>{q}</b><span>＋</span></div>' for q in qs)
            + "</div></section>")


def cta(brand):
    return (f'<section><div class="wrap"><div class="card center" style="background:linear-gradient(135deg,#6366f1,#a855f7);color:#fff;border:0;padding:72px">'
            f'<h2>Ready to get started?</h2><p style="opacity:.85;margin-bottom:32px">Join thousands of teams already using {E(brand)} to work smarter.</p>'
            f'<a class="btn2" style="background:#fff;color:#4f46e5">Start your free trial →</a></div></div></section>')


def footer(brand):
    cols = {"Product": ["Features", "Pricing", "Integrations", "Changelog"], "Company": ["About", "Blog", "Careers", "Press"],
            "Resources": ["Docs", "Help Center", "Community", "Status"], "Legal": ["Privacy", "Terms", "Security"]}
    return (f'<footer><div class="wrap"><div class="g4" style="grid-template-columns:2fr 1fr 1fr 1fr 1fr"><div><div class="logo">✦ {E(brand)}</div><p class="mute" style="margin-top:12px">Making work better for everyone.</p></div>'
            + "".join(f'<div><b>{k}</b>{"".join(f"<p class=mute style=margin-top:10px>{x}</p>" for x in v)}</div>' for k, v in cols.items())
            + f'</div><p class="mute center" style="margin-top:48px;font-size:14px">© 2026 {E(brand)}. All rights reserved. Made with ❤️</p></div></footer></body></html>')


def dashboard(r, brand, font, accent, dark):
    side = "".join(f'<div style="padding:10px 14px;border-radius:10px;margin:4px 0;{"background:linear-gradient(135deg,#6366f1,#a855f7);color:#fff" if i == 0 else ""}">{e} {t}</div>'
                   for i, (e, t) in enumerate([("🏠", "Dashboard"), ("📊", "Analytics"), ("👥", "Customers"), ("📦", "Products"), ("💬", "Messages"), ("⚙️", "Settings")]))
    rows = "".join(f'<tr><td style="padding:14px 0">{p[0]}</td><td class="mute">{p[1].split(",")[1].strip()}</td><td>${r.randint(200, 9000):,}</td>'
                   f'<td><span class="badge" style="margin:0;{"" if i % 3 else "background:#22c55e22;color:#16a34a"}">{"Completed" if i % 3 == 0 else "Pending"}</span></td></tr>'
                   for i, p in enumerate(PEOPLE))
    pts = " ".join(f"{i * 60},{200 - r.randint(20, 180)}" for i in range(12))
    return (head(f"{brand} Dashboard", font, accent, dark) +
            f'<div style="display:grid;grid-template-columns:250px 1fr;min-height:100vh"><aside class="card" style="border-radius:0;padding:24px"><div class="logo" style="margin-bottom:28px">✦ {E(brand)}</div>{side}</aside>'
            f'<main style="padding:32px"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:28px"><div><h2 style="font-size:30px;margin:0">Welcome back, Alex 👋</h2>'
            f'<p class="mute">Here\'s what\'s happening with your business today.</p></div><input placeholder="🔍 Search anything..."></div><div class="g4" style="margin-bottom:24px">'
            + "".join(f'<div class="card"><div class="mute" style="font-size:14px">{e} {l}</div><div style="font-size:32px;font-weight:800">{v}</div><div style="color:#22c55e;font-size:13px">↑ {r.randint(2, 30)}% from last month</div></div>'
                      for (v, l), e in zip([(f"${r.randint(20, 90)},{r.randint(100, 999)}", "Total Revenue"), (f"{r.randint(1, 9)},{r.randint(100, 999)}", "Active Users"),
                                            (f"{r.randint(200, 900)}", "New Orders"), (f"{r.uniform(2, 6):.1f}%", "Conversion Rate")], ["💰", "👥", "📦", "📈"]))
            + f'</div><div class="g3" style="grid-template-columns:2fr 1fr"><div class="card"><h3>Revenue Overview</h3><svg viewBox="0 0 660 200" style="width:100%;height:220px">'
            f'<polyline points="{pts}" fill="none" stroke="url(#g)" stroke-width="4"/><defs><linearGradient id="g"><stop offset="0" stop-color="#6366f1"/><stop offset="1" stop-color="#a855f7"/></linearGradient></defs></svg></div>'
            f'<div class="card"><h3>Recent Activity</h3>{"".join(f"<p class=mute style=margin:14px_0>✨ {p[0]} upgraded to Pro</p>".replace("_", " ") for p in PEOPLE[:4])}</div></div>'
            f'<div class="card" style="margin-top:24px"><h3>Recent Transactions</h3><table style="width:100%;border-collapse:collapse;margin-top:12px">{rows}</table></div></main></div></body></html>')


def settings(r, brand, font, accent, dark):
    def tog(on):
        return (f'<span style="width:46px;height:26px;border-radius:999px;display:inline-block;position:relative;background:{"linear-gradient(135deg,#6366f1,#a855f7)" if on else "#cbd5e1"}">'
                f'<i style="position:absolute;top:3px;{"right" if on else "left"}:3px;width:20px;height:20px;border-radius:50%;background:#fff"></i></span>')
    rows = "".join(f'<div style="display:flex;justify-content:space-between;align-items:center;padding:18px 0;border-bottom:1px solid #e2e8f055"><div><b>{t}</b><p class="mute" style="font-size:14px">{d}</p></div>{tog(r.random() > .4)}</div>'
                   for t, d in [("Email notifications", "Receive updates about your account activity"), ("Push notifications", "Get notified about important events"),
                                ("Two-factor authentication", "Add an extra layer of security"), ("Marketing emails", "Receive tips, news and offers"), ("Dark mode", "Switch to a darker theme")])
    return (head(f"Settings · {brand}", font, accent, dark) + nav(r, brand, ("Dashboard", "Projects", "Team", "Settings")) +
            f'<div class="wrap" style="padding-top:32px"><h2>Settings ⚙️</h2><p class="mute" style="margin-bottom:32px">Manage your account settings and preferences.</p>'
            f'<div style="display:grid;grid-template-columns:220px 1fr;gap:32px"><div>{"".join(f"<div class=card style=padding:12px_16px;margin-bottom:8px>{x}</div>".replace("_", " ") for x in ["👤 Profile", "🔔 Notifications", "🔒 Security", "💳 Billing", "🔗 Integrations"])}</div>'
            f'<div><div class="card" style="margin-bottom:24px"><h3>Profile</h3><div class="g3" style="grid-template-columns:1fr 1fr;margin-top:16px"><input value="Alex Morgan"><input value="alex@{brand.lower()}.com"></div>'
            f'<a class="btn" style="margin-top:20px">Save changes</a></div><div class="card"><h3>Preferences</h3>{rows}</div></div></div></div></body></html>')


def portfolio(r, brand, font, accent, dark):
    first = r.choice(["Alex", "Jordan", "Sam", "Taylor", "Riley"])
    proj = "".join(f'<div class="card" style="padding:0;overflow:hidden;text-align:left"><div style="height:200px;background:linear-gradient({r.randint(0, 360)}deg,#6366f1,#ec4899)"></div>'
                   f'<div style="padding:24px"><h3>{n}</h3><p class="mute">{d}</p><div style="margin-top:12px">{"".join(f"<span class=badge style=margin:0_6px_0_0>{t}</span>".replace("_", " ") for t in ts)}</div></div></div>'
                   for n, d, ts in [("AI Chat App", "A ChatGPT-style chat interface built with Next.js.", ["React", "OpenAI"]),
                                    ("E-commerce Platform", "Full-stack online store with Stripe payments.", ["Next.js", "Stripe"]),
                                    ("Task Manager", "Beautiful productivity app with drag and drop.", ["TypeScript", "Tailwind"])])
    return (head(f"{first} · Developer", font, accent, dark) + nav(r, f"{first}.dev", ("About", "Projects", "Skills", "Contact")) +
            f'<section class="center" style="position:relative;overflow:hidden"><div class="blob" style="top:-150px;left:20%"></div><div class="wrap"><span class="badge">👋 Available for work</span>'
            f'<h1>Hi, I\'m <span class="grad">{first}</span></h1><p class="mute" style="font-size:22px;margin:20px auto 32px;max-width:620px">A passionate full-stack developer crafting beautiful digital experiences.</p>'
            f'<a class="btn">View my work</a> &nbsp; <a class="btn2">Contact me</a></div></section>'
            f'<section class="center"><div class="wrap"><h2>Featured <span class="grad">Projects</span></h2><div class="g3" style="margin-top:40px">{proj}</div></div></section>'
            + stats(r) + footer(f"{first}.dev"))


def waitlist(r, brand, font, accent, dark):
    return (head(f"{brand} – Join the waitlist", font, accent, True) +
            f'<div style="min-height:100vh;display:grid;place-items:center;position:relative;overflow:hidden"><div class="blob" style="top:10%;left:10%"></div><div class="blob" style="bottom:0;right:10%"></div>'
            f'<div class="glass center" style="padding:56px;max-width:620px"><span class="badge">🚀 Launching soon</span><h1 style="font-size:52px">The future of <span class="grad">{E(r.choice(["work", "AI", "productivity", "finance"]))}</span> is coming</h1>'
            f'<p class="mute" style="margin:20px 0 32px">Be the first to experience {E(brand)}. Join the waitlist for early access and exclusive perks.</p>'
            f'<input placeholder="Enter your email"> <a class="btn">Join waitlist</a><p class="mute" style="margin-top:20px;font-size:14px">🔥 Join 2,400+ people already on the waitlist</p></div></div></body></html>')


def mobile(r, brand, font, accent, dark):
    phone = ('<div style="width:300px;height:600px;border-radius:44px;border:10px solid #111;margin:56px auto 0;background:linear-gradient(160deg,#6366f1,#a855f7);padding:24px;color:#fff;text-align:left">'
             + "".join(f'<div class="glass" style="padding:14px;margin-bottom:12px">{e} {t}</div>' for e, t in [("✅", "Morning workout"), ("📅", "Team standup 10:00"), ("💡", "Review AI insights"), ("🎯", "Hit 10k steps")]) + "</div>")
    return (head(f"{brand} – {r.choice(TAGS['mobile'])}", font, accent, dark) + nav(r, brand) +
            f'<section class="center"><div class="wrap"><span class="badge">📱 #1 App of the Day</span><h1>{E(r.choice(TAGS["mobile"]))} <span class="grad">✨</span></h1>'
            f'<p class="mute" style="font-size:20px;margin:20px auto 32px;max-width:560px">The all-in-one app that helps you plan, track and achieve your goals effortlessly.</p>'
            f'<a class="btn"> Download on the App Store</a> &nbsp; <a class="btn2">▶ Get it on Google Play</a>{phone}</div></section>' + features(r, 3) + testimonials(r) + footer(brand))


FAMILIES = ["ai-startup", "saas", "dashboard", "pricing", "settings", "portfolio", "waitlist", "mobile", "fintech", "course"]


def page(fam, r):
    brand, domain = name(r)
    font, accent = r.choice(FONTS), r.choice(ACCENTS)
    dark = r.random() < (0.7 if fam == "fintech" else 0.3)
    if fam == "dashboard":
        return brand, domain, dashboard(r, brand, font, accent, dark)
    if fam == "settings":
        return brand, domain, settings(r, brand, font, accent, dark)
    if fam == "portfolio":
        return brand, domain, portfolio(r, brand, font, accent, dark)
    if fam == "waitlist":
        return brand, domain, waitlist(r, brand, font, accent, dark)
    if fam == "mobile":
        return brand, domain, mobile(r, brand, font, accent, dark)
    tag = r.choice(TAGS.get(fam, TAGS["saas"] if fam in ("pricing",) else TAGS["ai-startup"]))
    sub = f"{brand} helps teams streamline workflows, boost productivity, and unlock their full potential with the power of AI."
    body = nav(r, brand)
    if fam == "pricing":
        body += pricing(r, True) + faq() + cta(brand)
    else:
        body += hero(r, brand, tag, sub) + logos(r) + features(r) + (stats(r) if r.random() > .3 else "") + testimonials(r)
        body += (pricing(r) if fam in ("saas", "course") or r.random() > .6 else "") + (faq() if r.random() > .5 else "") + cta(brand)
    return brand, domain, head(f"{brand} – {tag}", font, accent, dark) + body + footer(brand)


def main():
    r = random.Random(SEED)
    os.makedirs(OUT, exist_ok=True)
    index = []
    for fam in FAMILIES:
        for k in range(4):
            brand, domain, doc = page(fam, r)
            fn = f"{fam}-{k + 1}.html"
            with open(os.path.join(OUT, fn), "w") as f:
                f.write(doc)
            index.append({"file": fn, "family": fam, "brand": brand, "domain": domain})
    with open(os.path.join(OUT, "index.json"), "w") as f:
        json.dump(index, f, indent=1)
    print(len(index), "pages in", OUT)


if __name__ == "__main__":
    main()
