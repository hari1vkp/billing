import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type {
  MethodBreakdown,
  StatusBreakdown,
  TopProduct,
  TrendPoint,
} from '../types';
import { EmptyState, money, titleCase } from './UI';

const PRIMARY = 'var(--primary)';
const COMPARISON = 'var(--chart-comparison)';
const TEXT = 'var(--text)';
const MUTED = 'var(--muted-light)';
const GRID = 'var(--border-soft)';
const HOVER = 'var(--canvas)';
const COLORS = [PRIMARY, COMPARISON, 'var(--primary-dark)', 'var(--muted)', 'var(--on-dark-muted)'];

const AXIS = { fontSize: 11, fill: MUTED };

function compactMoney(value: number, currency: string): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency,
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(value);
}

function ChartEmpty({ label }: { label: string }) {
  return <EmptyState title="No data yet" description={label} />;
}

const tooltipStyle = {
  background: 'var(--surface)',
  borderRadius: 8,
  border: '1px solid var(--border)',
  boxShadow: 'var(--shadow-lg)',
  color: TEXT,
  fontSize: 12,
};

export function SalesTrendChart({
  data,
  currency = 'INR',
  height = 300,
}: {
  data: TrendPoint[];
  currency?: string;
  height?: number;
}) {
  if (!data?.length) return <ChartEmpty label="Sales trends will appear once invoices are created." />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="period" tick={AXIS} axisLine={false} tickLine={false} dy={8} minTickGap={16} />
        <YAxis
          tick={AXIS}
          axisLine={false}
          tickLine={false}
          width={52}
          tickFormatter={(value: number) => compactMoney(value, currency)}
        />
        <Tooltip
          contentStyle={tooltipStyle}
          formatter={(value) => money(Number(value), currency)}
        />
        <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, paddingTop: 8 }}
          formatter={(value) => <span className="muted">{value}</span>} />
        <Area
          type="monotone"
          dataKey="sales"
          name="Sales"
          stroke={PRIMARY}
          strokeWidth={2}
          fill={PRIMARY}
          fillOpacity={0.12}
          activeDot={{ r: 4 }}
        />
        <Area
          type="monotone"
          dataKey="collections"
          name="Collections"
          stroke={COMPARISON}
          strokeWidth={2}
          fill={COMPARISON}
          fillOpacity={0.08}
          activeDot={{ r: 4 }}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function SalesBarChart({
  data,
  currency = 'INR',
  height = 320,
}: {
  data: TrendPoint[];
  currency?: string;
  height?: number;
}) {
  if (!data?.length) return <ChartEmpty label="Sales data for the selected period is empty." />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barGap={4} accessibilityLayer>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="period" tick={AXIS} axisLine={false} tickLine={false} dy={8} minTickGap={16} />
        <YAxis
          tick={AXIS}
          axisLine={false}
          tickLine={false}
          width={52}
          tickFormatter={(value: number) => compactMoney(value, currency)}
        />
        <Tooltip
          contentStyle={tooltipStyle}
          cursor={{ fill: HOVER }}
          formatter={(value) => money(Number(value), currency)}
        />
        <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, paddingTop: 8 }}
          formatter={(value) => <span className="muted">{value}</span>} />
        <Bar dataKey="sales" name="Sales" fill={PRIMARY} radius={[3, 3, 0, 0]} maxBarSize={26} isAnimationActive={false} />
        <Bar
          dataKey="collections"
          name="Collections"
          fill={COMPARISON}
          radius={[3, 3, 0, 0]}
          maxBarSize={26}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function PaymentMethodsChart({
  data,
  currency = 'INR',
  height = 280,
}: {
  data: MethodBreakdown[];
  currency?: string;
  height?: number;
}) {
  if (!data?.length) return <ChartEmpty label="Payment methods will appear after the first collection." />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie
          data={data}
          dataKey="amount"
          nameKey="method"
          cx="50%"
          cy="46%"
          innerRadius={58}
          outerRadius={86}
          paddingAngle={2}
          stroke="var(--surface)"
          strokeWidth={2}
        >
          {data.map((entry, index) => (
            <Cell key={`${entry.method}-${index}`} fill={COLORS[index % COLORS.length]} />
          ))}
        </Pie>
        <Tooltip
          contentStyle={tooltipStyle}
          formatter={(value) => money(Number(value), currency)}
        />
        <Legend
          iconType="circle"
          iconSize={8}
          wrapperStyle={{ fontSize: 12 }}
          formatter={(value) => titleCase(String(value))}
        />
      </PieChart>
    </ResponsiveContainer>
  );
}

export function StatusBreakdownChart({
  data,
  currency = 'INR',
  height = 260,
}: {
  data: StatusBreakdown[];
  currency?: string;
  height?: number;
}) {
  if (!data?.length) return <ChartEmpty label="Invoice status breakdown is unavailable." />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart
        data={data}
        layout="vertical"
        margin={{ top: 4, right: 24, left: 8, bottom: 0 }}
        barCategoryGap={14}
      >
        <CartesianGrid horizontal={false} stroke={GRID} />
        <XAxis
          type="number"
          tick={AXIS}
          axisLine={false}
          tickLine={false}
          tickFormatter={(value: number) => compactMoney(value, currency)}
        />
        <YAxis
          type="category"
          dataKey="status"
          tick={AXIS}
          axisLine={false}
          tickLine={false}
          width={100}
          tickFormatter={(value: string) => titleCase(value)}
        />
        <Tooltip
          contentStyle={tooltipStyle}
          cursor={{ fill: HOVER }}
          formatter={(value) => money(Number(value), currency)}
        />
        <Bar dataKey="amount" name="Amount" radius={[0, 3, 3, 0]} maxBarSize={20}>
          {data.map((entry, index) => (
            <Cell key={`${entry.status}-${index}`} fill={COLORS[index % COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function TopProductsChart({
  data,
  currency = 'INR',
  height = 300,
}: {
  data: TopProduct[];
  currency?: string;
  height?: number;
}) {
  const rows = data?.slice(0, 6) ?? [];
  if (!rows.length) return <ChartEmpty label="Top products will appear once sales are recorded." />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart
        data={rows}
        layout="vertical"
        margin={{ top: 4, right: 24, left: 8, bottom: 0 }}
        barCategoryGap={12}
      >
        <CartesianGrid horizontal={false} stroke={GRID} />
        <XAxis
          type="number"
          tick={AXIS}
          axisLine={false}
          tickLine={false}
          tickFormatter={(value: number) => compactMoney(value, currency)}
        />
        <YAxis
          type="category"
          dataKey="name"
          tick={AXIS}
          axisLine={false}
          tickLine={false}
          width={110}
          tickFormatter={(value: string) =>
            value.length > 16 ? `${value.slice(0, 15)}…` : value
          }
        />
        <Tooltip
          contentStyle={tooltipStyle}
          cursor={{ fill: HOVER }}
          formatter={(value) => money(Number(value), currency)}
        />
        <Bar dataKey="revenue" name="Revenue" fill={COMPARISON} radius={[0, 3, 3, 0]} maxBarSize={18} />
      </BarChart>
    </ResponsiveContainer>
  );
}
