import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { Button, Card, CardHeader, Field, Input, Select, formatDate, money, titleCase } from './UI';
import { cycleLabels, type PayrollStaff } from './StaffPayoutModal';

type Due = PayrollStaff & {amount_due: number; period_label: string};
interface History {
  items: {
    id: string; staff_name: string; category: string; period_label: string;
    amount: number; payment_method: string; paid_at: string;
  }[];
  total: number;
  summary: {total_paid_this_month: number; cash_paid: number; upi_bank_paid: number; advances_given: number};
}
const emptyFilters = {staff_user_id: '', pay_cycle: '', category: '', from_date: '', to_date: ''};

export function StaffPayoutHistory({members, revision, currency, onPay}: {
  members: PayrollStaff[]; revision: number; currency: string; onPay: (staff: PayrollStaff) => void;
}) {
  const [filters, setFilters] = useState(emptyFilters);
  const [history, setHistory] = useState<History>();
  const [due, setDue] = useState<Due[]>([]);
  const [page, setPage] = useState(1);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setHistory(undefined);
    setError('');
    void Promise.all([
      api.get<History>('/staff-expenses', {...filters, page}),
      api.get<{items: Due[]}>('/staff-expenses/due'),
    ]).then(([list, dueList]) => {
      if (active) { setHistory(list); setDue(dueList.items); }
    }).catch(error => { if (active) setError(error.message); });
    return () => { active = false; };
  }, [filters, page, revision]);

  function filter(key: keyof typeof emptyFilters, value: string) {
    setFilters(previous => ({...previous, [key]: value}));
    setPage(1);
  }

  return <>
    <Card>
      <CardHeader title="Due for payout" />
      {!due.length ? <p className="muted small">{history ? 'No salaries due for the current pay periods.' : 'Checking current pay periods…'}</p> :
        <ul className="payroll-due">{due.map(person => <li key={person.id}>
          <span><strong>{person.full_name}</strong> <small className="muted">{person.period_label}</small></span>
          <span className="num">{money(person.amount_due, currency)}</span>
          <Button size="sm" variant="secondary" onClick={() => onPay({...person, salary_amount: person.amount_due})}>Pay / Log Expense</Button>
        </li>)}</ul>}
    </Card>
    <Card>
      <CardHeader title="Staff payout history" />
      {history && <div className="form-grid form-grid--2 payroll-totals">
        <span>Paid this month <strong>{money(history.summary.total_paid_this_month, currency)}</strong></span>
        <span>Cash in results <strong>{money(history.summary.cash_paid, currency)}</strong></span>
        <span>UPI and bank in results <strong>{money(history.summary.upi_bank_paid, currency)}</strong></span>
        <span>Advances in results <strong>{money(history.summary.advances_given, currency)}</strong></span>
      </div>}
      <div className="form-grid form-grid--2 payroll-filters">
        <Field label="Employee"><Select value={filters.staff_user_id} onChange={event => filter('staff_user_id', event.target.value)}>
          <option value="">All employees</option>
          {members.map(member => <option key={member.id} value={member.id}>{member.full_name}</option>)}
        </Select></Field>
        <Field label="Pay cycle"><Select value={filters.pay_cycle} onChange={event => filter('pay_cycle', event.target.value)}>
          <option value="">All cycles</option>
          {Object.entries(cycleLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          <option value="one_time">One-time</option>
        </Select></Field>
        <Field label="Category"><Select value={filters.category} onChange={event => filter('category', event.target.value)}>
          <option value="">All categories</option>
          {['salary','advance','allowance','bonus','reimbursement'].map(category => <option key={category} value={category}>{titleCase(category)}</option>)}
        </Select></Field>
        <Field label="From"><Input type="date" value={filters.from_date} onChange={event => filter('from_date', event.target.value)} /></Field>
        <Field label="To"><Input type="date" value={filters.to_date} onChange={event => filter('to_date', event.target.value)} /></Field>
      </div>
      {error ? <p className="alert alert--error" role="alert">{error}</p> : !history ? <p role="status">Loading payouts…</p> :
        !history.items.length ? <p className="muted">No payouts match these filters.</p> :
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th>Employee</th><th>Category</th><th>Period</th><th>Method</th><th>Paid</th><th className="text-right">Amount</th></tr></thead>
          <tbody>{history.items.map(item => <tr key={item.id}>
            <td>{item.staff_name}</td><td>{titleCase(item.category)}</td><td>{item.period_label}</td>
            <td>{item.payment_method === 'upi' ? 'UPI' : titleCase(item.payment_method)}</td>
            <td>{formatDate(item.paid_at)}</td><td className="text-right num">{money(item.amount, currency)}</td>
          </tr>)}</tbody>
        </table></div>}
      {history && history.total > 50 && <div className="row-actions">
        <Button size="sm" variant="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
        <Button size="sm" variant="secondary" disabled={page * 50 >= history.total} onClick={() => setPage(page + 1)}>Next</Button>
      </div>}
    </Card>
  </>;
}
