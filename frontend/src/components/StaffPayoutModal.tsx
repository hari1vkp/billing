import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { Button, Field, Input, Modal, Select, useToast } from './UI';

export type PayCycle = 'daily' | 'weekly' | 'monthly';
export interface PayrollStaff {
  id: string;
  full_name: string;
  salary_cycle?: PayCycle | null;
  salary_amount?: number | null;
  salary_active?: boolean;
}

export const cycleLabels = {daily: 'Daily', weekly: 'Weekly', monthly: 'Monthly'} as const;

const categories = {salary: 'Salary', advance: 'Advance', allowance: 'Allowance / Expense', bonus: 'Bonus', reimbursement: 'Reimbursement'};
const methods = {cash_drawer: 'Cash from Register', upi: 'UPI', bank_transfer: 'Bank Transfer'};

function labelFor(cycle: string) {
  const day = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric'}).format(new Date());
  if (cycle === 'monthly') return day.replace(/^\d+ /, '');
  if (cycle === 'weekly') {
    const utc = new Date(day + ' 00:00:00 UTC');
    utc.setUTCDate(utc.getUTCDate() + 3 - ((utc.getUTCDay() + 6) % 7));
    const week = Math.ceil(((utc.getTime() - Date.UTC(utc.getUTCFullYear(), 0, 1)) / 86400000 + 1) / 7);
    return `Week ${week} (${day.replace(/^\d+ /, '')})`;
  }
  return day;
}

interface Props {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
  staff?: PayrollStaff;
  cashOnly?: boolean;
}

export function StaffPayoutModal({open, onClose, onSaved, staff, cashOnly = false}: Props) {
  const toast = useToast();
  const [roster, setRoster] = useState<PayrollStaff[]>([]);
  const [selected, setSelected] = useState('');
  const [category, setCategory] = useState('salary');
  const [cycle, setCycle] = useState<string>(staff?.salary_cycle ?? 'daily');
  const [period, setPeriod] = useState(() => labelFor(staff?.salary_cycle ?? 'daily'));
  const [amount, setAmount] = useState(() => staff?.salary_amount != null ? String(staff.salary_amount) : '');
  const [method, setMethod] = useState(cashOnly ? 'cash_drawer' : 'upi');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const person = staff ?? roster.find(member => member.id === selected);

  function applyDefaults(member?: PayrollStaff) {
    const nextCycle = member?.salary_cycle ?? 'daily';
    setCycle(nextCycle);
    setPeriod(labelFor(nextCycle));
    setAmount(member?.salary_amount != null ? String(member.salary_amount) : '');
  }

  useEffect(() => {
    if (!open) return;
    setSelected(staff?.id ?? '');
    setCategory('salary');
    applyDefaults(staff);
    setMethod(cashOnly ? 'cash_drawer' : 'upi');
    setNotes('');
    setError('');
    if (staff) return;
    let active = true;
    void api.get<{items: PayrollStaff[]}>('/staff-expenses/roster')
      .then(data => { if (active) setRoster(data.items); })
      .catch(error => { if (active) setError(error.message); });
    return () => { active = false; };
  }, [open, staff, cashOnly]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving || !person) return;
    setSaving(true);
    setError('');
    try {
      await api.post('/staff-expenses', {
        staff_user_id: person.id, category, pay_cycle: cycle, amount, period_label: period,
        payment_method: method, notes: notes.trim() || null,
      });
      toast.success('Staff payout recorded.');
      onSaved();
      onClose();
    } catch (error) { setError(error instanceof Error ? error.message : 'Could not record staff payout.'); }
    finally { setSaving(false); }
  }

  return <Modal open={open} onClose={saving ? () => undefined : onClose} title="Pay / Log Expense"
    subtitle={staff?.full_name} footer={<><Button variant="secondary" disabled={saving} onClick={onClose}>Cancel</Button>
      <Button type="submit" form="staff-payout-form" loading={saving} disabled={!person}>Record payout</Button></>}>
    <form id="staff-payout-form" className="form-stack" onSubmit={submit}>
      {error && <p className="alert alert--error" role="alert">{error}</p>}
      {!staff && <Field label="Employee"><Select required value={selected} onChange={event => {
        setSelected(event.target.value); applyDefaults(roster.find(member => member.id === event.target.value));
      }}><option value="">Select employee</option>
        {roster.map(member => <option key={member.id} value={member.id}>{member.full_name}</option>)}</Select></Field>}
      <div className="form-grid form-grid--2">
        <Field label="Category"><Select value={category} onChange={event => {
          const next = event.target.value;
          setCategory(next);
          if (next === 'salary') applyDefaults(person);
          else {
            setCycle('one_time');
            setPeriod(labelFor('one_time'));
            setAmount('');
          }
        }}>{Object.entries(categories).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</Select></Field>
        <Field label="Pay cycle"><Select value={cycle} onChange={event => {
          setCycle(event.target.value); setPeriod(labelFor(event.target.value));
        }}>{Object.entries(cycleLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          <option value="one_time">One-time</option></Select></Field>
        <Field label="Amount"><Input className="num" required type="number" min="0.01" step="0.01" value={amount} onChange={event => setAmount(event.target.value)} /></Field>
        <Field label="Period"><Input required value={period} maxLength={120} onChange={event => setPeriod(event.target.value)} /></Field>
      </div>
      {cashOnly ? <p>Cash from Register</p> : <Field label="Payment method">
        <Select value={method} onChange={event => setMethod(event.target.value)}>
          {Object.entries(methods).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </Select></Field>}
      {method === 'cash_drawer' && <p className="muted small">This will be recorded as a Cash Out in your active shift Z-Report.</p>}
      <Field label="Notes"><Input value={notes} maxLength={1000} onChange={event => setNotes(event.target.value)} /></Field>
    </form>
  </Modal>;
}
