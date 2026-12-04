import { useEffect, useState } from "react";
import { api } from "../api/client";
import { flushWorkspace } from "../workspace";
import { Button, Field, Input, Loader } from "./UI";
interface Policy {
  enabled: boolean;
  directory: string;
  interval_hours: number;
  retain: number;
  last_success: string | null;
  last_error: string | null;
  last_file: string | null;
}
export function AutomaticBackup() {
  const [policy, setPolicy] = useState<Policy>();
  const [message, setMessage] = useState<{ text: string; error?: boolean }>();
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void api
      .get<Policy>("/desktop/automatic-backup")
      .then(setPolicy)
      .catch((e) => setMessage({ text: String(e), error: true }));
  }, []);
  async function save(run = false) {
    if (!policy) return;
    setBusy(true);
    setMessage(undefined);
    try {
      await flushWorkspace();
      const updated = await api.patch<Policy>(
        "/desktop/automatic-backup",
        policy,
      );
      setPolicy(updated);
      if (run) setPolicy(await api.post<Policy>("/desktop/automatic-backup/run"));
      setMessage({
        text: run ? "Backup saved and verified." : "Automatic backup settings saved.",
      });
    } catch (e) {
      setMessage({ text: e instanceof Error ? e.message : String(e), error: true });
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="settings-panel" aria-labelledby="automatic-backups">
      <h4 id="automatic-backups">Automatic backups</h4>
      {!policy && !message && <Loader label="Loading backup settings…" />}
      {policy && (
        <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
          <fieldset className="settings-fields" disabled={busy} aria-labelledby="automatic-backups">
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={policy.enabled}
                onChange={(e) =>
                  setPolicy({ ...policy, enabled: e.target.checked })
                }
              />
              <span className="checkbox-row__text">
                Enable automatic backups
                <small>BillFlow catches up on overdue backups the next time it opens.</small>
              </span>
            </label>
            <Field label="Backup folder (full path)" hint="Choose a folder on another drive to protect against disk failure.">
              <Input
                required
                value={policy.directory}
                onChange={(e) =>
                  setPolicy({ ...policy, directory: e.target.value })
                }
              />
            </Field>
            <div className="form-grid form-grid--2">
              <Field label="Interval in hours" hint="1–168 hours">
                <Input
                  type="number"
                  min={1}
                  max={168}
                  required
                  value={policy.interval_hours || ""}
                  onChange={(e) =>
                    setPolicy({ ...policy, interval_hours: Number(e.target.value) })
                  }
                />
              </Field>
              <Field label="Number of backups to keep" hint="1–90 copies">
                <Input
                  type="number"
                  min={1}
                  max={90}
                  required
                  value={policy.retain || ""}
                  onChange={(e) =>
                    setPolicy({ ...policy, retain: Number(e.target.value) })
                  }
                />
              </Field>
            </div>
            <div className="settings-backup-status">
              <strong>Last successful backup</strong>
              <p className="muted">{policy.last_success
                ? new Date(policy.last_success).toLocaleString()
                : "No backups yet"}</p>
              {policy.last_file && <p className="muted">{policy.last_file}</p>}
            </div>
            {policy.last_error && (
              <p className="alert alert--error" role="alert">Last backup failed. {policy.last_error}</p>
            )}
            <div className="settings-actions">
              <Button type="submit" variant="secondary">Save backup settings</Button>
              <Button onClick={(event) => {
                if (event.currentTarget.form?.reportValidity()) void save(true);
              }}>Back up now</Button>
            </div>
          </fieldset>
        </form>
      )}
      {message && (
        <p className={`alert alert--${message.error ? "error" : "info"}`} role={message.error ? "alert" : "status"}>
          {message.text}
        </p>
      )}
    </section>
  );
}
