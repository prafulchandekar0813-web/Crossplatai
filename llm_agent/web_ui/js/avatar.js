// The person's picture (or their first letter), the crown for Master, and the tag under their name.
import { h } from "./dom.js";

const CROWN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 8.5l4.6 4 4.4-7 4.4 7 4.6-4-1.7 10.5H4.7L3 8.5z" fill="currentColor" stroke="#7a5200" stroke-width="1.1" stroke-linejoin="round"/>' +
  '<circle cx="3" cy="8" r="1.5" fill="currentColor" stroke="#7a5200" stroke-width="1"/><circle cx="12" cy="4.6" r="1.5" fill="currentColor" stroke="#7a5200" stroke-width="1"/><circle cx="21" cy="8" r="1.5" fill="currentColor" stroke="#7a5200" stroke-width="1"/></svg>';

// "Administrator", "Master", "Pro", "Manager" or "Member". A manager who also pays shows both ("Manager · Pro").
export function planTag(user) {
  if (!user) return "";
  if (user.role === "admin") return "Administrator";
  const plan = user.plan === "master" ? "Master" : user.plan === "pro" ? "Pro" : "";
  if (user.manager) return plan ? "Manager · " + plan : "Manager";
  return plan || "Member";
}

export const planClass = (user) => (user && user.plan === "master" ? "master" : user && user.plan === "pro" ? "pro" : "");

// Put the letter, the photo and the crown into an element that is already a circle (the sidebar's span or the Home page's button).
export function fillAvatar(el, user) {
  const crowned = !!user && (user.plan === "master" || user.role === "admin");
  el.classList.toggle("crowned", crowned);
  el.replaceChildren(h("span", { class: "avatar-letter" }, ((user && user.user_id) || "?")[0].toUpperCase()));
  if (user && user.photo) {
    const img = h("img", { class: "avatar-img", alt: "", src: "/api/account/photo?v=" + user.photo, decoding: "async" });
    img.addEventListener("error", () => img.remove());
    el.append(img);
  }
  if (crowned) { const c = h("span", { class: "crown", title: user.role === "admin" ? "Administrator" : "Master member", "aria-hidden": "true" }); c.innerHTML = CROWN; el.append(c); }
  return el;
}

// size: the circle's width in px. The crown sits on the top edge for Master (and for the administrator, who has every feature).
export function avatarEl(user, { size = 30, cls = "avatar" } = {}) {
  const el = h("span", { class: cls, style: { width: size + "px", height: size + "px", fontSize: Math.round(size * 0.42) + "px" } });
  return fillAvatar(el, user);
}

// The tag as a small pill (Pro blue, Master gold).
export function planPill(user) {
  return h("span", { class: "plan-pill " + (user && user.role === "admin" ? "admin" : planClass(user)) }, planTag(user));
}

// A square, 512 px, centre-cropped copy of a chosen file, as a JPEG data address. Phone photos are several MB; the server then only gets a small file.
export async function squareDataUrl(file, side = 512) {
  const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  const s = Math.min(bmp.width, bmp.height), c = document.createElement("canvas");
  c.width = c.height = Math.min(side, s);
  c.getContext("2d").drawImage(bmp, (bmp.width - s) / 2, (bmp.height - s) / 2, s, s, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.9);
}
