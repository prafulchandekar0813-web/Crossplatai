// Account: Profile (name, phone, e-mail with a verification code) and Subscription (Free / Pro / Master, paid through Razorpay).
import { api } from "./api.js";
import { h, toast, fmtDuration } from "./dom.js";
import { passwordDialog } from "./views.js";
import { avatarEl, planPill, squareDataUrl } from "./avatar.js";

const page = (title, lede, ...body) => h("div", { class: "page" }, h("h2", null, title), h("p", { class: "lede" }, lede), ...body);
const errorNote = (e) => h("div", { class: "form-error" }, e.message || String(e));
const num = (n) => Number(n).toLocaleString();

function busy(button, label, fn) {
  return async (...args) => {
    const was = button.textContent; button.disabled = true; button.textContent = label;
    try { await fn(...args); } finally { button.disabled = false; button.textContent = was; }
  };
}

// ================================================================================ Profile
export class ProfileView {
  // getUser(): the signed-in user as the app knows it; onUser(): ask the app to reload it (the photo and plan show in the sidebar)
  constructor({ getUser = () => null, onUser = async () => {} } = {}) { this.el = h("div"); this.getUser = getUser; this.onUser = onUser; }

  async load() {
    let data;
    try { data = await api("/api/account"); } catch (e) { this.el.replaceChildren(page("Profile", "", errorNote(e))); return; }
    if (!data.profile) { this.el.replaceChildren(page("Profile", "The administrator account has no personal profile. It has every feature.")); return; }
    this.paint(data.profile);
  }

  paint(p) {
    const name = h("input", { id: "pf-name", type: "text", maxlength: "60", value: p.name, autocomplete: "name" });
    const phone = h("input", { id: "pf-phone", type: "tel", maxlength: "24", value: p.phone, autocomplete: "tel", placeholder: "+91 98765 43210" });
    const email = h("input", { id: "pf-email", type: "email", maxlength: "254", value: p.email, autocomplete: "email", placeholder: "you@gmail.com" });
    const save = h("button", { class: "btn primary", type: "submit" }, "Save profile");
    const form = h("form", { onsubmit: (e) => e.preventDefault() },
      h("div", { class: "field" }, h("label", { for: "pf-name" }, "Name"), name),
      h("div", { class: "field" }, h("label", { for: "pf-phone" }, "Phone number"), phone, h("span", { class: "help" }, "Digits only, with a country code if you like.")),
      h("div", { class: "field" }, h("label", { for: "pf-email" }, "E-mail ", p.email ? h("span", { class: `tag ${p.email_verified ? "ok" : "warn"}` }, p.email_verified ? "Verified" : "Not verified") : null), email),
      save);
    save.onclick = busy(save, "Saving…", async () => {
      try { const r = await api("/api/account/profile", { method: "POST", body: { name: name.value, phone: phone.value, email: email.value } }); toast("Profile saved"); this.paint(r.profile); }
      catch (e) { toast(e.message, { kind: "bad" }); }
    });
    this.el.replaceChildren(page("Profile", `Signed in as ${p.user_id}.`, this.photoBox(), form, this.verifyBox(p), this.improveBox(),
      h("div", { style: { marginTop: "24px" } }, h("button", { class: "btn", type: "button", onclick: passwordDialog }, "Change password"))));
  }

  /** The profile photo: pick a picture, it is cropped to a square here and again on the server; Master members get a crown on it. */
  photoBox() {
    const box = h("div", { class: "photo-box" });
    const draw = () => {
      const u = this.getUser();
      const pick = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", hidden: true, "aria-label": "Choose a profile photo" });
      const up = h("button", { class: "btn", type: "button" }, u && u.photo ? "Change photo" : "Add a photo");
      const rm = u && u.photo ? h("button", { class: "btn quiet", type: "button" }, "Remove") : null;
      up.onclick = () => pick.click();
      pick.onchange = async () => {
        const f = pick.files[0]; if (!f) return;
        up.disabled = true; up.textContent = "Uploading…";
        try {
          let image;
          try { image = await squareDataUrl(f); } catch { image = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(f); }); }
          await api("/api/account/photo", { method: "POST", body: { image } });
          await this.onUser(); toast("Photo saved"); draw();
        } catch (e) { toast(e.message, { kind: "bad" }); up.disabled = false; up.textContent = "Add a photo"; }
      };
      if (rm) rm.onclick = async () => { try { await api("/api/account/photo", { method: "DELETE" }); await this.onUser(); toast("Photo removed"); draw(); } catch (e) { toast(e.message, { kind: "bad" }); } };
      box.replaceChildren(avatarEl(u, { size: 72, cls: "avatar big" }),
        h("div", null, h("div", { class: "photo-name" }, h("b", null, u ? u.user_id : ""), " ", planPill(u)), h("div", { class: "row" }, up, rm, pick),
          h("span", { class: "help" }, "PNG, JPEG, WebP or GIF. It is cropped to a square." + (u && u.plan === "master" ? " Your crown shows on it." : ""))));
    };
    draw();
    return box;
  }

  /** The "help improve the assistant" switch: on by default, always visible, and says exactly what is and is not recorded. */
  improveBox() {
    const box = h("div", { class: "verify-box", style: { marginTop: "24px" } });
    api("/api/account/improve").then(({ share }) => {
      const sw = h("input", { type: "checkbox", id: "pf-improve", ...(share ? { checked: "" } : {}) });
      sw.onchange = async () => { try { await api("/api/account/improve", { method: "POST", body: { share: sw.checked } }); toast(sw.checked ? "Thank you. Anonymous notes are on." : "Switched off. Nothing is recorded for your tasks."); } catch (e) { toast(e.message, { kind: "bad" }); sw.checked = !sw.checked; } };
      box.replaceChildren(h("label", { for: "pf-improve", style: { display: "flex", gap: "10px", alignItems: "center" } }, sw, h("b", null, "Help improve the assistant")),
        h("p", { class: "muted" }, "While it works, the assistant can leave short, generic notes such as \"the guide for patching files was unclear\", and the system counts how often each tool worked or failed. "
          + "This is how its guides get better for everyone, without anyone reading your chats."),
        h("p", { class: "muted" }, "Never recorded: your messages, files, memories, app content, names or keys. Notes are cleaned of personal details, carry no username and are deleted after 30 days. "
          + "Only the administrator and managers can see them. Switch it off any time and nothing is recorded for your tasks."));
    }).catch(() => {});
    return box;
  }

  verifyBox(p) {
    if (!p.email || p.email_verified) return null;
    if (!p.email_ready) return h("p", { class: "muted" }, "Verifying e-mail is not set up on this server yet. The administrator needs to add the Gmail app password.");
    const code = h("input", { type: "text", inputmode: "numeric", maxlength: "6", placeholder: "6-digit code", autocomplete: "one-time-code", "aria-label": "Verification code", hidden: true });
    const send = h("button", { class: "btn", type: "button" }, "Send me a code");
    const check = h("button", { class: "btn primary", type: "button", hidden: true }, "Verify");
    send.onclick = busy(send, "Sending…", async () => {
      try { const r = await api("/api/account/email/send", { method: "POST" }); toast(`A code was sent to ${r.to}`); code.hidden = check.hidden = false; code.focus(); send.textContent = "Send again"; }
      catch (e) { toast(e.message, { kind: "bad" }); }
    });
    check.onclick = busy(check, "Checking…", async () => {
      try { const r = await api("/api/account/email/verify", { method: "POST", body: { code: code.value } }); toast("E-mail verified"); this.paint(r.profile); }
      catch (e) { toast(e.message, { kind: "bad" }); }
    });
    return h("div", { class: "verify-box" }, h("b", null, "Verify your e-mail"), h("p", { class: "muted" }, `We send a 6-digit code to ${p.email}. It works for 10 minutes.`),
      h("div", { class: "form-row" }, send, code, check));
  }
}

// ================================================================================ Subscription
export class SubscriptionView {
  constructor({ onUser = async () => {} } = {}) { this.el = h("div"); this.period = "monthly"; this.onUser = onUser; }

  async load() {
    let data;
    try { data = await api("/api/account"); } catch (e) { this.el.replaceChildren(page("Subscription", "", errorNote(e))); return; }
    this.data = data; this.paint();
    this.onUser();                                                // the tag and crown in the sidebar follow the plan shown here
  }

  /** Called when Razorpay sends the user back to the site, or from "Check payment". */
  async confirm(orderId) {
    try {
      const r = await api("/api/account/subscribe/confirm", { method: "POST", body: { order_id: orderId } });
      toast(r.paid ? `Payment received. You are on ${r.plan.plan === "master" ? "Master" : "Pro"} now.` : "The payment has not been completed yet.", { kind: r.paid ? "info" : "bad" });
    } catch (e) { toast(e.message, { kind: "bad" }); }
    await this.load();
  }

  paint() {
    const { plan, payments_ready: ready } = this.data;
    const t = plan.terms, lim = plan.limits, cur = plan.plan;
    const money = (n) => new Intl.NumberFormat(undefined, { style: "currency", currency: plan.currency, maximumFractionDigits: 0 }).format(n);
    const names = { free: "Free", pro: "Pro", master: "Master" };

    const status = [h("span", { class: "tag accent" }, `${names[cur]} plan`)];
    if (plan.expires_at) status.push(h("span", { class: "muted" }, ` renews or ends on ${new Date(plan.expires_at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })}`));
    const meters = [];
    if (lim.daily_tokens) meters.push(this.meter("Tokens used today", lim.tokens_used, lim.daily_tokens, num));
    if (lim.cooldown_seconds) meters.push(h("div", { class: "form-error" }, `Chat is paused. It is available again in ${fmtDuration(lim.cooldown_seconds * 1000)}.`));
    if (lim.apps_per_month) meters.push(this.meter("Apps used this month", lim.apps_used, lim.apps_per_month, num));

    const seg = h("div", { class: "seg", role: "group", "aria-label": "Billing period" }, ...["monthly", "yearly"].map((p) =>
      h("button", { class: "btn small", type: "button", "aria-pressed": String(this.period === p), onclick: () => { this.period = p; this.paint(); } }, p === "monthly" ? "Monthly" : "Yearly")));

    const tier = (id, blurb, lines) => {
      const price = id === "free" ? money(0) : money(plan.prices[id][this.period]);
      const btn = id === "free" ? h("button", { class: "btn", type: "button", disabled: true }, cur === "free" ? "Your plan" : "Included")
        : h("button", { class: `btn ${cur === id ? "" : "primary"}`, type: "button", disabled: !ready }, cur === id ? "Renew" : `Choose ${names[id]}`);
      if (id !== "free") btn.onclick = busy(btn, "Opening payment…", async () => {
        try { const r = await api("/api/account/subscribe", { method: "POST", body: { plan: id, period: this.period } }); location.assign(r.url); }
        catch (e) { toast(e.message, { kind: "bad" }); }
      });
      return h("div", { class: "tier", "aria-current": String(cur === id) }, h("h3", null, names[id]),
        h("div", { class: "tier-price" }, price, id === "free" ? h("small", null, " forever") : h("small", null, this.period === "monthly" ? " / month" : " / year")),
        h("p", { class: "muted" }, blurb), h("ul", null, ...lines.map((l) => h("li", null, l))), btn);
    };
    const tiers = h("div", { class: "tiers" },
      tier("free", "To try the assistant.", ["Chat, write code and see the preview", "Cannot build or manage apps", `${num(t.free_daily_tokens)} tokens a day, then a ${t.free_cooldown_hours} hour cool-down`]),
      tier("pro", "For people building their own apps.", ["Everything in Free, with no token limit", `Build and manage ${t.pro_apps_per_month} apps a month`]),
      tier("master", "For heavy use.", ["Everything in Pro", "Unlimited apps and unlimited use"]));

    const check = h("button", { class: "btn", type: "button" }, "I have paid: check my payment");
    check.onclick = busy(check, "Checking…", async () => {
      const { orders } = await api("/api/account/subscribe/pending");
      if (!orders.length) { toast("No payment is waiting to be checked."); return; }
      await this.confirm(orders[0]);
    });
    this.el.replaceChildren(page("Subscription", "Pick the plan that fits. You pay on Razorpay's secure page, never here.",
      h("div", { style: { marginBottom: "14px" } }, ...status), ...meters,
      cur === "master" && !plan.expires_at ? null : seg, tiers,
      !ready && cur !== "master" ? h("p", { class: "muted", style: { marginTop: "14px" } }, "Online payment is not set up on this server yet. Ask the administrator to upgrade your plan.") : null,
      cur === "master" && !plan.expires_at ? null : h("div", { style: { marginTop: "18px" } }, check)));
  }

  meter(label, used, total, fmt) {
    const pct = Math.min(100, Math.round((used / total) * 100));
    return h("div", { class: "meter" }, h("div", { class: "meter-top" }, h("span", null, label), h("span", null, `${fmt(used)} of ${fmt(total)}`)),
      h("div", { class: "meter-bar" }, h("i", { class: pct >= 85 ? "hot" : "", style: { width: `${pct}%` } })));
  }
}
