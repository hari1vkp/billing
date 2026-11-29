import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { Card, CardHeader, Field, Select, money } from './UI';

type Period = 'day' | 'week' | 'month';
interface ExpenseTotals { total_paid: number; cash_paid: number; upi_bank_paid: number; }

export function PayrollAnalytics({ currency }: {currency: string}) {
  const [period, setPeriod] = useState<Period>('month');
  const [totals, setTotals] = useState<ExpenseTotals>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    setTotals(undefined);
    setFailed(false);
    void api.get<ExpenseTotals>('/analytics/staff-expenses', {period})
      .then(data => { if (active) setTotals(data); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [period]);

  return <Card>
    <CardHeader title="Staff & Payroll Expenses" action={<Field label="Payroll period">
      <Select value={period} onChange={event => setPeriod(event.target.value as Period)}>
        <option value="day">Day</option><option value="week">Week</option><option value="month">Month</option>
      </Select>
    </Field>} />
    {totals ? <>
      <strong className="num">{money(totals.total_paid, currency)}</strong>
      <p className="muted small">Cash {money(totals.cash_paid, currency)} · UPI and bank {money(totals.upi_bank_paid, currency)}</p>
    </> : <p role="status">{failed ? 'Payroll totals could not load.' : 'Loading payroll totals…'}</p>}
  </Card>;
}
