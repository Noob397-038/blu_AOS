// Blu's accounts (bluaos/accounts.py): the forms for Settings › Accounts and the setup wizard's Accounts step.
// accountForms(snapshot, t, ask, redraw) -> [form, ...]: one per service. A secret typed goes into Blu's vault through
// the bridge and its field is emptied; the page only ever says whether one is set. t(key) words "accounts.<key>".
function accountForms(accounts, t, ask, redraw) {
  const open = accounts.vault === "unlocked";
  const error = (code) => { const k = "accounts.error." + code, w = t(k); return w === k ? t("accounts.error.failed") : w; };
  return accounts.services.map((s) => {
    const fields = el("div", { class: "acc-fields" });
    const input = (name, value, type, label) => {
      const id = `acc-${s.id}-${name}`;
      fields.append(el("label", { for: id }, label),
        el("input", { type, id, name, value: value ?? "", autocomplete: type === "password" ? "new-password" : "off",
          spellcheck: "false", ...(open ? {} : { disabled: "" }) }));
      return fields.lastChild;
    };
    for (const [name, value] of Object.entries(s.blu)) input(name, value, "text", t(`accounts.${s.id}.${name}`));
    // Google: the same account as Blu's Gmail unless another address is typed (Siam, 7 Nov).
    if (s.from_gmail) fields.querySelector(`#acc-${s.id}-address`).placeholder =
      t("accounts.google.from_gmail").replace("{address}", s.from_gmail);
    for (const [name, set] of Object.entries(s.secrets)) {
      input(name, "", "password", t(`accounts.${s.id}.${name}`)).placeholder = t(set ? "accounts.secret.set" : "accounts.secret.unset");
    }
    if (s.admin_kind) input("admin", s.admin, "text", t(`accounts.${s.id}.admin`));
    const said = el("div", { class: "error" });
    const save = el("button", { type: "submit", class: "primary", ...(open ? {} : { disabled: "" }) }, t("accounts.save"));
    const remove = el("button", { type: "button", ...(s.set && open ? {} : { hidden: "" }) }, t("accounts.remove"));
    // WhatsApp: Blu's number is linked in the shell's WhatsApp Web; its state, and the button that shows its QR code.
    // Google: signing Blu in by hand, once, in Blu's own Chrome (Google asks a person on a new device; 8 Nov).
    const signIn = s.sign_in ? el("button", { type: "button", dataset: { signIn: s.id } }, t("accounts.google.sign_in")) : "";
    if (signIn) signIn.onclick = async () => {
      const result = JSON.parse(await ask("signInGoogle"));
      said.textContent = result.ok ? t("accounts.google.sign_in_open") : error(result.error);
    };
    const linked = s.link === "reading" || s.link === "linked";
    const link = s.link === undefined || !s.set ? "" : el("button", { type: "button", dataset: { link: s.id } },
      t(linked ? "accounts.whatsapp.show" : "accounts.whatsapp.link"));
    const linkState = s.link === undefined || !s.set ? "" :
      mark(t("accounts.whatsapp.state." + s.link), linked ? "good" : s.link === "elsewhere" ? "bad" : "");
    const form = el("form", { class: "card", dataset: { account: s.id } },
      el("div", { class: "option" }, el("div", {}, el("b", {}, t("accounts." + s.id)), el("span", {}, t(`accounts.${s.id}.hint`))),
        s.set ? mark(t("accounts.set"), "good") : "", linkState),
      fields, el("div", { class: "acc-actions" }, save, link, signIn, remove), said);
    if (link) link.onclick = async () => {
      const result = JSON.parse(await ask("linkWhatsApp"));
      said.textContent = result.ok ? "" : error(result.error);
    };
    form.onsubmit = async (e) => {
      e.preventDefault();
      const values = Object.fromEntries([...form.querySelectorAll("input")].map((i) => [i.name, i.value]));
      const result = JSON.parse(await ask("saveAccount", s.id, JSON.stringify(values)));
      form.querySelectorAll("input[type=password]").forEach((i) => { i.value = ""; });
      said.textContent = result.ok ? "" : error(result.error);
      if (result.ok) { document.activeElement?.blur(); await redraw(); }
    };
    remove.onclick = async () => {
      const result = JSON.parse(await ask("removeAccount", s.id));
      said.textContent = result.ok ? "" : error(result.error);
      if (result.ok) await redraw();
    };
    return form;
  });
}

// The people Blu may write to (bluaos/accounts.py save_people): a name and an email or a WhatsApp number each. The whole
// list is saved at once; an empty row is dropped.
function peopleCard(accounts, t, ask, redraw) {
  const open = accounts.vault === "unlocked";
  const error = (code) => { const k = "accounts.error." + code, w = t(k); return w === k ? t("accounts.error.failed") : w; };
  const rows = el("div", { class: "people" });
  const row = (p = {}) => {
    const field = (name, value) => el("input", { type: "text", name, value: value || "", placeholder: t("accounts.people." + name),
      "aria-label": t("accounts.people." + name), autocomplete: "off", spellcheck: "false", ...(open ? {} : { disabled: "" }) });
    const line = el("div", { class: "person" }, field("name", p.name), field("email", p.email), field("whatsapp", p.whatsapp));
    const remove = el("button", { type: "button", title: t("accounts.people.remove"), ...(open ? {} : { disabled: "" }) }, icon("close"));
    remove.onclick = () => line.remove();
    line.append(remove);
    return line;
  };
  for (const person of accounts.people || []) rows.append(row(person));
  if (!(accounts.people || []).length) rows.append(row());
  const said = el("div", { class: "error" });
  const add = el("button", { type: "button", ...(open ? {} : { disabled: "" }) }, t("accounts.people.add"));
  add.onclick = () => rows.append(row());
  const save = el("button", { type: "submit", class: "primary", ...(open ? {} : { disabled: "" }) }, t("accounts.save"));
  const form = el("form", { class: "card", id: "acc-people" },
    el("div", { class: "option" }, el("div", {}, el("b", {}, t("accounts.people")), el("span", {}, t("accounts.people.hint")))),
    rows, el("div", { class: "acc-actions" }, save, add), said);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const people = [...rows.querySelectorAll(".person")].map((line) =>
      Object.fromEntries([...line.querySelectorAll("input")].map((i) => [i.name, i.value])));
    const result = JSON.parse(await ask("savePeople", JSON.stringify(people)));
    said.textContent = result.ok ? "" : error(result.error);
    if (result.ok) { document.activeElement?.blur(); await redraw(); }
  };
  return form;
}
