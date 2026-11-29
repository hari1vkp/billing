import { useEffect, useState } from 'react';
import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { SalesBarChart } from '../components/Charts';
import { Badge, Button, Loader, Select, StatusBadge, formatDate, money, titleCase, todayInput } from '../components/UI';
import { useAuth } from '../context/AuthContext';
import type { AnalyticsResponse, InvoiceListItem, Paginated } from '../types';
import './Dashboard.css';

interface OverviewMetrics {
  today_sales: number;
  today_profit: number | null;
  available_stock: number;
  low_stock_products: number;
}

type Result<T> = T | 'error' | null;
const quantity = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 3 });
const refreshInterval = 30_000;
const invoiceStatuses = ['paid', 'partially_paid', 'unpaid', 'draft', 'cancelled'] as const;

function reportingPeriod(weeks: number) {
  const to = todayInput();
  const [year, month, day] = to.split('-').map(Number);
  const from = new Date(Date.UTC(year, month - 1, day - (weeks * 7 - 1))).toISOString().slice(0, 10);
  return { from_date: from, to_date: to };
}

function Metric({ label, value, note, href, noteTone = 'neutral' }: {
  label: string; value: string; note: string; href?: string; noteTone?: 'neutral' | 'warning' | 'info';
}) {
  return (
    <div className={`ds-card dashboard-metric${href ? ' dashboard-metric--linked' : ''}`}>
      <dt>
        {href ? <Link to={href} aria-label={`${label}, review in Inventory`}>
          {label} <ArrowRight size={14} aria-hidden="true" />
        </Link> : label}
      </dt>
      <dd>{value}</dd>
      <dd className="dashboard-metric__note"><Badge tone={noteTone}>{note}</Badge></dd>
    </div>
  );
}

export function Dashboard() {
  const { business, user } = useAuth();
  const [weeks, setWeeks] = useState(4);
  const [metrics, setMetrics] = useState<Result<OverviewMetrics>>(null);
  const [report, setReport] = useState<Result<AnalyticsResponse>>(null);
  const [invoices, setInvoices] = useState<Result<InvoiceListItem[]>>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    let pending = false;
    async function refresh() {
      if (pending || document.hidden) return;
      pending = true;
      const period = reportingPeriod(weeks);

      const jobs = [
        api.get<OverviewMetrics>('/analytics/overview').then(
          (data) => { if (active) setMetrics(data); },
          () => { if (active) setMetrics('error'); },
        ),
        api.get<AnalyticsResponse>('/analytics', period).then(
          (data) => { if (active) setReport(data); },
          () => { if (active) setReport('error'); },
        ),
        api.get<Paginated<InvoiceListItem>>('/invoices', { ...period, page_size: 5 }).then(
          (data) => { if (active) setInvoices(data.items); },
          () => { if (active) setInvoices('error'); },
        ),
      ];

      try {
        await Promise.all(jobs);
      } finally {
        pending = false;
      }
    }

    const refreshOnReturn = () => { void refresh(); };
    void refresh();
    const timer = window.setInterval(() => { void refresh(); }, refreshInterval);
    window.addEventListener('focus', refreshOnReturn);
    document.addEventListener('visibilitychange', refreshOnReturn);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener('focus', refreshOnReturn);
      document.removeEventListener('visibilitychange', refreshOnReturn);
    };
  }, [weeks, retry]);

  const currency = business?.currency ?? 'INR';
  const zero = new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: 0 }).format(0);
  const amount = (value: number) => value === 0 ? zero : money(value, currency);
  const snapshot = metrics && metrics !== 'error' ? metrics : null;
  const analytics = report && report !== 'error' ? report : null;
  const period = reportingPeriod(weeks);
  const trend = analytics?.weekly_trend?.slice(-weeks) ?? [];
  const statuses = invoiceStatuses.map((status) => ({
    status,
    count: analytics?.status_breakdown.find((entry) => entry.status === status)?.count ?? 0,
  }));
  const totalStatuses = statuses.reduce((total, { count }) => total + count, 0);

  function changeRange(value: number) {
    setReport(null);
    setInvoices(null);
    setWeeks(value);
  }

  function retryDashboard() {
    if (metrics === 'error') setMetrics(null);
    if (report === 'error') setReport(null);
    if (invoices === 'error') setInvoices(null);
    setRetry((count) => count + 1);
  }

  return (
    <section className="dashboard" aria-labelledby="dashboard-title">
      <header className="dashboard-header">
        <div>
          <h1 id="dashboard-title" className="ds-title">Dashboard</h1>
          <p>{business?.name ?? user?.business_name ?? 'Your workspace'}</p>
        </div>
        <div className="dashboard-header__actions">
          <Select aria-label="Date range" value={weeks} onChange={(event) => changeRange(Number(event.target.value))}>
            <option value={2}>Last 2 weeks</option>
            <option value={4}>Last 4 weeks</option>
            <option value={8}>Last 8 weeks</option>
          </Select>
        </div>
      </header>

      {(metrics === 'error' || report === 'error' || invoices === 'error') && (
        <div className="dashboard-notice" role="alert">
          <span>Some dashboard data couldn’t load.</span>
          <Button variant="secondary" size="sm" onClick={retryDashboard}>Retry</Button>
        </div>
      )}

      <dl className="dashboard-kpis" aria-label="Key metrics">
        <Metric label="Total sales (invoiced)" value={analytics ? amount(analytics.summary.total_sales) : '—'}
          note={snapshot ? `${amount(snapshot.today_sales)} today` : 'Selected period'} noteTone="info" />
        <Metric label="Today’s profit" value={snapshot ? snapshot.today_profit === null ? 'Unavailable' : amount(snapshot.today_profit) : '—'}
          note={snapshot?.today_profit === null ? 'Product cost unavailable' : 'Current day'} />
        <Metric label="Available stock" value={snapshot ? quantity.format(snapshot.available_stock) : '—'}
          note="Sellable units on hand" />
        <Metric label="Low stock" value={snapshot ? quantity.format(snapshot.low_stock_products) : '—'}
          note="At or below threshold" noteTone={snapshot?.low_stock_products ? 'warning' : 'neutral'}
          href="/admin/inventory?low_stock_only=true" />
      </dl>

      <div className="dashboard-insights">
        <section className="ds-card dashboard-panel dashboard-trend" aria-labelledby="dashboard-trend-title">
          <div className="dashboard-panel__header">
            <div>
              <h2 id="dashboard-trend-title">Sales and collections</h2>
              <p>{formatDate(period.from_date)} to {formatDate(period.to_date)}</p>
            </div>
          </div>
          {analytics && <dl className="dashboard-collections">
            <div><dt>Total collected</dt><dd>{amount(analytics.summary.total_collections)}</dd></div>
            <div><dt>Pending receivables <small>All dates</small></dt><dd>{amount(analytics.summary.outstanding)}</dd></div>
          </dl>}
          {report === null ? <div className="dashboard-chart-message" role="status"><Loader label="Loading trends…" /></div>
            : trend.some(({ sales, collections }) => sales || collections)
              ? <SalesBarChart data={trend} currency={currency} height={216} />
              : <p className="dashboard-chart-message">{report === 'error'
                ? 'Trend data is unavailable.' : 'No sales or collections in this period.'}</p>}
        </section>

        <section className="ds-card dashboard-panel dashboard-statuses" aria-labelledby="dashboard-status-title">
          <div className="dashboard-panel__header">
            <div>
              <h2 id="dashboard-status-title">Invoice status</h2>
              <p>Invoices issued in this period</p>
            </div>
          </div>
          {analytics ? <ul className="dashboard-status-list">
            {statuses.map(({ status, count }) => <li key={status}>
              <div><span>{status === 'partially_paid' ? 'Partial' : titleCase(status)}</span><strong>{quantity.format(count)}</strong></div>
              <progress value={count} max={Math.max(totalStatuses, 1)} aria-label={status === 'partially_paid' ? 'Partial' : titleCase(status)} />
            </li>)}
          </ul> : <p className="dashboard-list-message">{report === 'error' ? 'Invoice statuses are unavailable.' : 'Loading invoice statuses…'}</p>}
        </section>
      </div>

      <section className="ds-card dashboard-panel dashboard-activity" aria-labelledby="dashboard-activity-title">
        <div className="dashboard-panel__header">
          <div>
            <h2 id="dashboard-activity-title">Recent invoices</h2>
            <p>Latest invoices in the selected period</p>
          </div>
          <Link to="/admin/billing" className="text-link">View all invoices <ArrowRight size={14} aria-hidden="true" /></Link>
        </div>
        {Array.isArray(invoices) && invoices.length ? <ul className="dashboard-invoice-list">
          {invoices.map((invoice) => (
            <li key={invoice.id}>
              <div className="dashboard-invoice-list__identity">
                <Link to={`/admin/billing?q=${encodeURIComponent(invoice.invoice_number)}`}>{invoice.invoice_number}</Link>
                <span>{invoice.customer_name ?? 'Walk-in customer'}</span>
              </div>
              <time dateTime={invoice.issue_date}>{formatDate(invoice.issue_date)}</time>
              <StatusBadge status={invoice.status} />
              <strong>{amount(invoice.total_amount)}</strong>
            </li>
          ))}
        </ul> : <p className="dashboard-list-message">{invoices === null ? 'Loading invoices…'
          : invoices === 'error' ? 'Recent invoices are unavailable.' : 'No invoices in this period.'}</p>}
      </section>
    </section>
  );
}
