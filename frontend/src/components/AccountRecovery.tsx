import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { isTauri, saveExportBytes } from "../tauri";
import { Button, Card, CardHeader, Field, Input, Modal } from "./UI";
export function RecoverySettings() {
  const [configured, setConfigured] = useState(false);
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (isTauri())
      void api
        .get<{ configured: boolean }>("/auth/recovery-key")
        .then((x) => setConfigured(x.configured))
        .catch((e) => setMessage(String(e)));
  }, []);
  if (!isTauri()) return null;
  async function generate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      const result = await api.post<{ recovery_key: string }>(
        "/auth/recovery-key",
        { current_password: password },
      );
      setKey(result.recovery_key);
      setConfigured(true);
      setPassword("");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card>
      <CardHeader
        title="Offline account recovery"
        subtitle={
          configured
            ? "A recovery key is configured."
            : "Create a recovery key before you need it."
        }
      />
      <p className="muted small">
        Keep the key somewhere safe, away from this computer. You can use it once
        to reset your owner password offline. Replacing it invalidates the old key.
      </p>
      {message && <p className="alert alert--error" role="alert">{message}</p>}
      <form className="settings-recovery-form" onSubmit={generate}>
        <Field label="Current owner password">
          <Input
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <Button type="submit" loading={busy}>
          {configured ? "Replace recovery key" : "Generate recovery key"}
        </Button>
      </form>
      {key && (
        <div className="settings-panel settings-recovery-key">
          <p className="small" role="status">Recovery key generated. Save it before leaving Settings.</p>
          <code>
            {key}
          </code>
          <div className="settings-actions">
            <Button
              variant="secondary"
              onClick={() =>
                void saveExportBytes(
                  "billflow-recovery-key.txt",
                  Array.from(
                    new TextEncoder().encode(
                      "BillFlow owner recovery key\n" +
                        key +
                        "\nKeep private. One use only.\n",
                    ),
                  ),
                ).catch((e) => { if (String(e) !== "Cancelled") setMessage(String(e)); })
              }
            >
              Save recovery key
            </Button>
            <Button variant="secondary" onClick={() => setKey("")}>
              Hide key
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}
export function OfflineRecovery() {
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [key, setKey] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  if (!isTauri()) return null;
  async function reset(e: FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setMessage("New passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const r = await api.post<{ message: string }>("/auth/recover-offline", {
        email,
        recovery_key: key,
        new_password: password,
      });
      setMessage(r.message);
      setKey("");
      setPassword("");
      setConfirm("");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        Forgot password? Use recovery key
      </Button>
      <Modal
        title="Recover local owner account"
        open={open}
        onClose={() => {
          if (!busy) {
            setOpen(false);
            setKey("");
            setPassword("");
            setConfirm("");
          }
        }}
      >
        <p>
          Use the recovery key previously saved from Settings. BillFlow cannot
          recover a lost key or bypass your password. No internet is required.
        </p>
        <form className="form-stack" onSubmit={reset}>
          {message && <p className="alert alert--info" role="status">{message}</p>}
          <Field label="Owner email">
            <Input
              type="email"
              value={email}
              required
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
          <Field label="Recovery key">
            <Input
              autoComplete="off"
              value={key}
              required
              onChange={(e) => setKey(e.target.value)}
            />
          </Field>
          <Field label="New password">
            <Input
              type="password"
              autoComplete="new-password"
              required
              minLength={8}
              maxLength={72}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <Field label="Confirm new password">
            <Input
              type="password"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </Field>
          <Button type="submit" loading={busy}>
            Reset password
          </Button>
        </form>
      </Modal>
    </>
  );
}
export function StaffPasswordReset({ id, name }: { id: string; name: string }) {
  const [open, setOpen] = useState(false);
  const [owner, setOwner] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function reset(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api.post<{ message: string }>(
        `/auth/staff/${id}/reset-password`,
        { current_password: owner, new_password: password },
      );
      setOwner("");
      setPassword("");
      setMessage(r.message);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
        Reset password
      </Button>
      <Modal
        title={`Reset password · ${name}`}
        open={open}
        onClose={() => {
          if (!busy) {
            setOpen(false);
            setOwner("");
            setPassword("");
          }
        }}
      >
        <form className="form-stack" onSubmit={reset}>
          {message && <p className="alert alert--info" role="status">{message}</p>}
          <Field label="Your owner password">
            <Input
              type="password"
              required
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
            />
          </Field>
          <Field label="New staff password">
            <Input
              type="password"
              required
              minLength={8}
              maxLength={72}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <Button type="submit" loading={busy}>
            Reset staff password
          </Button>
        </form>
      </Modal>
    </>
  );
}
