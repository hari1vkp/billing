import { useEffect, useState } from "react";
import { api } from "../api/client";
import { flushWorkspace } from "../workspace";
import { Button, Field, Input } from "./UI";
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
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void api
      .get<Policy>("/desktop/automatic-backup")
      .then(setPolicy)
      .catch((e) => setMessage(String(e)));
  }, []);
  async function save(run = false) {
    if (!policy) return;
    setBusy(true);
    setMessage("");
    try {
      await flushWorkspace();
      const updated = await api.patch<Policy>(
        "/desktop/automatic-backup",
        policy,
      );
      setPolicy(
        run ? await api.post<Policy>("/desktop/automatic-backup/run") : updated,
      );
      setMessage(
        run ? "Backup saved and verified." : "Automatic backup settings saved.",
      );
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <h3>Automatic backups</h3>
      <p>
        Runs while BillFlow is open; overdue backups run on the next launch. A
        backup on this same disk does not protect against disk failure. Choose
        another drive when available. Backup files contain private, unencrypted
        business data.
      </p>
      {message && <p role="status">{message}</p>}
      {policy && (
        <fieldset disabled={busy}>
          <label>
            <input
              type="checkbox"
              checked={policy.enabled}
              onChange={(e) =>
                setPolicy({ ...policy, enabled: e.target.checked })
              }
            />{" "}
            Enable automatic backups
          </label>
          <Field label="Backup folder (full path)">
            <Input
              value={policy.directory}
              onChange={(e) =>
                setPolicy({ ...policy, directory: e.target.value })
              }
            />
          </Field>
          <Field label="Interval in hours">
            <Input
              type="number"
              min={1}
              max={168}
              value={policy.interval_hours}
              onChange={(e) =>
                setPolicy({ ...policy, interval_hours: Number(e.target.value) })
              }
            />
          </Field>
          <Field label="Number of backups to keep">
            <Input
              type="number"
              min={1}
              max={90}
              value={policy.retain}
              onChange={(e) =>
                setPolicy({ ...policy, retain: Number(e.target.value) })
              }
            />
          </Field>
          <p>
            Last successful backup:{" "}
            {policy.last_success
              ? new Date(policy.last_success).toLocaleString()
              : "Not yet completed"}
          </p>
          {policy.last_file && (
            <p style={{ overflowWrap: "anywhere" }}>
              Saved to: {policy.last_file}
            </p>
          )}
          {policy.last_error && (
            <p role="alert">Last backup failed: {policy.last_error}</p>
          )}
          <Button variant="secondary" onClick={() => void save()}>
            Save backup settings
          </Button>
          <Button onClick={() => void save(true)}>Back up now</Button>
        </fieldset>
      )}
    </section>
  );
}
