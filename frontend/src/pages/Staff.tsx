import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  RotateCcw,
  Search,
  ShieldCheck,
  Trash2,
  UserPlus,
  Users,
} from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  Input,
  Loader,
  Modal,
  PageHeader,
  Select,
  formatDate,
  initials,
  money,
  useToast,
} from '../components/UI';
import type { AppUser } from '../types';
import { cycleLabels, StaffPayoutModal, type PayCycle, type PayrollStaff } from '../components/StaffPayoutModal';
import { StaffPayoutHistory } from '../components/StaffPayoutHistory';
import '../components/StaffPayroll.css';

type Member = AppUser & PayrollStaff;
const emptyPay = {salary_cycle: '' as PayCycle | '', salary_amount: '', salary_active: true};
const cycleSuffix = {daily: 'day', weekly: 'week', monthly: 'mo'};

function Compensation({value, onChange}: {
  value: typeof emptyPay; onChange: (value: typeof emptyPay) => void;
}) {
  return <div className="form-stack payroll-compensation">
    <h3>Compensation</h3>
    <div className="form-grid form-grid--2">
      <Field label="Pay cycle"><Select value={value.salary_cycle}
        onChange={event => onChange({...value, salary_cycle: event.target.value as PayCycle | ''})}>
        <option value="">Unpaid</option>
        {Object.entries(cycleLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </Select></Field>
      {value.salary_cycle && <Field label="Salary rate"><Input required type="number" min="0.01" step="0.01"
        value={value.salary_amount} onChange={event => onChange({...value, salary_amount: event.target.value})} /></Field>}
    </div>
    {value.salary_cycle && <label><input type="checkbox" checked={value.salary_active}
      onChange={event => onChange({...value, salary_active: event.target.checked})} /> Salary active</label>}
  </div>;
}


export function Staff() {
  const { user, business } = useAuth();
  const currency = business?.currency ?? 'INR';
  const [pay, setPay] = useState(emptyPay);
  const [editTarget, setEditTarget] = useState<Member>();
  const [payTarget, setPayTarget] = useState<PayrollStaff>();
  const [revision, setRevision] = useState(0);
  const payrollChanged = () => setRevision(value => value + 1);

  function compensationPayload() {
    return {...pay, salary_cycle: pay.salary_cycle || null,
      salary_amount: pay.salary_cycle ? pay.salary_amount : null};
  }

  async function saveCompensation(event: FormEvent) {
    event.preventDefault();
    if (!editTarget || saving) return;
    setSaving(true);
    try {
      const updated = await api.patch<PayrollStaff>(`/staff/${editTarget.id}/compensation`, compensationPayload());
      setMembers(previous => previous.map(member => member.id === updated.id ? {...member, ...updated} : member));
      setEditTarget(undefined);
      payrollChanged();
      toast.success('Compensation saved.');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not save compensation.');
    } finally { setSaving(false); }
  }

  const toast = useToast();
  const [members, setMembers] = useState<Member[]>([]);
  const [loading, setLoading] = useState(true);
  const [queryInput, setQueryInput] = useState('');
  const [query, setQuery] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [toggleTarget, setToggleTarget] = useState<AppUser | null>(null);
  const [form, setForm] = useState({
    full_name: '',
    email: '',
    phone: '',
    password: '',
    role: 'staff',
  });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setMembers(await api.get<Member[]>('/business/users'));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not load staff members.');
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(queryInput.trim().toLowerCase()), 250);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const visible = query
    ? members.filter((member) =>
        [member.full_name, member.email, member.phone]
          .some((value) => (value ?? '').toLowerCase().includes(query)),
      )
    : members;

  async function createMember(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    try {
      const created = await api.post<Member>('/business/users', {
        full_name: form.full_name.trim(),
        email: form.email.trim(),
        ...(form.phone.trim() ? { phone: form.phone.trim() } : {}),
        password: form.password,
        role: form.role,
        ...(form.role === 'staff' ? compensationPayload() : {}),
      });
      setMembers((previous) => [...previous, created]);
      setModalOpen(false);
      payrollChanged();
      setForm({ full_name: '', email: '', phone: '', password: '', role: 'staff' });
      toast.success('Team member added successfully.');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not add the team member.');
    } finally {
      setSaving(false);
    }
  }

  async function toggleActive() {
    if (!toggleTarget) return;
    setSaving(true);
    try {
      const updated = await api.patch<AppUser>(`/business/users/${toggleTarget.id}`, {
        is_active: !toggleTarget.is_active,
      });
      setMembers((previous) =>
        previous.map((member) => (member.id === updated.id ? { ...member, ...updated } : member)),
      );
      toast.success(updated.is_active ? 'Team member activated.' : 'Team member deactivated.');
      setToggleTarget(null);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update the team member.');
    } finally {
      setSaving(false);
    }
  }

  async function changeRole(member: AppUser, role: string) {
    if (member.role === role) return;
    try {
      const updated = await api.patch<AppUser>(`/business/users/${member.id}`, { role });
      setMembers((previous) =>
        previous.map((entry) => (entry.id === member.id ? { ...entry, ...updated } : entry)),
      );
      toast.success(`${member.full_name} is now a ${role}.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not change the role.');
      await load();
    }
  }

  return (
    <>
      <PageHeader
        title="Staff"
        subtitle="Manage who can use the POS and what they can access"
        actions={
          <Button icon={<UserPlus size={16} />} onClick={() => { setPay(emptyPay); setModalOpen(true); }}>
            Add staff
          </Button>
        }
      />

      <Card className="filter-bar">
        <div className="filter-bar__search">
          <Search size={17} />
          <Input
            value={queryInput}
            onChange={(event) => setQueryInput(event.target.value)}
            placeholder="Search by name, email or phone…"
            aria-label="Search staff"
          />
        </div>
        <span className="muted small">{members.length} team member{members.length === 1 ? '' : 's'}</span>
      </Card>

      <Card padded={false}>
        {loading ? (
          <Loader label="Loading staff…" full />
        ) : visible.length ? (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Contact</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Joined</th>
                  <th>Compensation</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((member) => (
                  <tr key={member.id}>
                    <td>
                      <div className="cell-with-icon">
                        <span className="avatar avatar--sm">{initials(member.full_name)}</span>
                        <strong>{member.full_name}</strong>
                      </div>
                    </td>
                    <td>
                      <strong className="small">{member.email}</strong>
                      <small className="cell-sub">{member.phone || '—'}</small>
                    </td>
                    <td>
                      <Select
                        value={member.role === 'owner' ? 'owner' : 'staff'}
                        aria-label={`Role for ${member.full_name}`}
                        onChange={(event) => void changeRole(member, event.target.value)}
                      >
                        <option value="staff">Staff</option>
                        <option value="owner">Owner</option>
                      </Select>
                    </td>
                    <td>
                      <Badge tone={member.is_active ? 'success' : 'neutral'} dot>
                        {member.is_active ? 'Active' : 'Inactive'}
                      </Badge>
                    </td>
                    <td>{member.role !== 'staff' ? '—' : member.salary_cycle && member.salary_active !== false
                      ? <span className="badge-soft payroll-rate">{money(Number(member.salary_amount), currency)} / {cycleSuffix[member.salary_cycle]}</span>
                      : <span className="muted small">{member.salary_cycle ? 'Paused' : 'Unpaid'}</span>}</td>
                    <td>
                      <div className="row-actions row-actions--end">
                        {member.role === 'staff' && <>
                          <Button size="sm" variant="secondary" onClick={() => {
                            setPay({salary_cycle: member.salary_cycle ?? '', salary_active: member.salary_active !== false,
                              salary_amount: member.salary_amount == null ? '' : String(member.salary_amount)});
                            setEditTarget(member);
                          }}>Edit pay</Button>
                          {member.is_active && <Button size="sm" variant="secondary" onClick={() => setPayTarget(member)}>Pay / Log Expense</Button>}
                        </>}
                        {member.id !== user?.id && (
                          <button
                            type="button"
                            className={`icon-btn ${member.is_active ? 'icon-btn--danger' : 'icon-btn--success'}`}
                            title={member.is_active ? 'Deactivate' : 'Activate'}
                            onClick={() => setToggleTarget(member)}
                          >
                            {member.is_active ? <Trash2 size={15} /> : <RotateCcw size={15} />}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            title="No staff members found"
            description={query ? 'Try a different search.' : 'Add a team member to help with billing.'}
            icon={<Users size={24} />}
          />
        )}
      </Card>

      <StaffPayoutHistory members={members.filter(member => member.role === 'staff')}
        currency={currency} revision={revision} onPay={setPayTarget} />
      <StaffPayoutModal key={payTarget?.id} open={Boolean(payTarget)} staff={payTarget}
        onClose={() => setPayTarget(undefined)} onSaved={payrollChanged} />
      <Modal open={Boolean(editTarget)} onClose={() => { if (!saving) setEditTarget(undefined); }}
        title="Edit compensation" subtitle={editTarget?.full_name}
        footer={<Button type="submit" form="staff-compensation-form" loading={saving}>Save compensation</Button>}>
        <form id="staff-compensation-form" onSubmit={saveCompensation}>
          <Compensation value={pay} onChange={setPay} />
        </form>
      </Modal>

      <Card className="staff-info-card">
        <ShieldCheck size={18} />
        <div>
          <strong>Staff accounts are POS-only</strong>
          <p>Staff can bill, collect payments and make limited stock adjustments. Only owners can see analytics, reports and settings.</p>
        </div>
      </Card>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="Add a staff member"
        subtitle="They will be able to sign in to the POS immediately."
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" form="staff-create-form" loading={saving}>Add staff</Button>
          </>
        }
      >
        <form id="staff-create-form" onSubmit={createMember} className="form-stack">
          <div className="form-grid form-grid--2">
            <Field label="Full name" required>
              <Input required value={form.full_name}
                onChange={(event) => setForm({ ...form, full_name: event.target.value })} />
            </Field>
            <Field label="Email" required>
              <Input type="email" required value={form.email}
                onChange={(event) => setForm({ ...form, email: event.target.value })} />
            </Field>
          </div>
          <div className="form-grid form-grid--2">
            <Field label="Phone">
              <Input value={form.phone}
                onChange={(event) => setForm({ ...form, phone: event.target.value })} />
            </Field>
            <Field label="Role" required>
              <Select value={form.role} onChange={(event) => setForm({ ...form, role: event.target.value })}>
                <option value="staff">Staff — POS only</option>
                <option value="owner">Owner — full access</option>
              </Select>
            </Field>
          </div>
          {form.role === 'staff' && <Compensation value={pay} onChange={setPay} />}
          <Field label="Temporary password" required hint="At least 8 characters — share it with them securely.">
            <Input type="password" required minLength={8} value={form.password}
              onChange={(event) => setForm({ ...form, password: event.target.value })} />
          </Field>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(toggleTarget)}
        onClose={() => setToggleTarget(null)}
        onConfirm={() => void toggleActive()}
        title={toggleTarget?.is_active ? 'Deactivate this member?' : 'Activate this member?'}
        description={
          toggleTarget?.is_active
            ? `${toggleTarget.full_name} will no longer be able to sign in. You can reactivate them at any time.`
            : `${toggleTarget?.full_name ?? 'This member'} will regain POS access.`
        }
        confirmLabel={toggleTarget?.is_active ? 'Deactivate' : 'Activate'}
        danger={Boolean(toggleTarget?.is_active)}
        loading={saving}
      />
    </>
  );
}
