import { useEffect, useState } from 'react';
import { ArrowRight, BookOpen, Building2, Check, CirclePlay, ReceiptText, Settings2, Users } from 'lucide-react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { Badge, Modal } from '../components/UI';
import { useAuth } from '../context/AuthContext';
import { isGstRegistered } from '../gst';
import type { Customer, Paginated, Product } from '../types';
import { defaultRegion, readOnboarding, saveOnboarding, type OnboardingState, type Task } from './state';

const tasks = [
  { id: 'profile', title: 'Complete your organization profile', description: 'Add an address or logo to identify your business.',
    label: 'Edit profile', path: '/setup', icon: Building2 },
  { id: 'payments', title: 'Configure tax or payment preferences', description: 'Set up a tax ID or add a UPI address for payments.',
    label: 'Open settings', path: '/admin/settings', icon: Settings2 },
  { id: 'client', title: 'Add your first customer or item', description: 'Save a customer for invoicing, or add an item to Inventory.',
    label: 'Add a customer', path: '/admin/customers?new=true', icon: Users },
  { id: 'invoice', title: 'Create and send your first invoice', description: 'Create an invoice, share its link, and mark this step done.',
    label: 'Create an invoice', path: '/admin/billing?new=onboarding', icon: ReceiptText },
] as const;

export function Welcome() {
  const { user, business } = useAuth();
  const id = user!.id;
  const navigate = useNavigate();
  const [state, setState] = useState((): OnboardingState => readOnboarding(id) ?? {
    region: defaultRegion(), step: 1, finished: true, done: {},
  });
  const [hasCustomerOrItem, setHasCustomerOrItem] = useState(false);
  const [showTour, setShowTour] = useState(false);

  useEffect(() => {
    let active = true;
    async function readProgress() {
      const [customers, products] = await Promise.allSettled([
        api.get<Paginated<Customer>>('/customers', { page_size: 200 }),
        api.get<Paginated<Product>>('/products', { page_size: 200 }),
      ]);
      if (active) {
        setHasCustomerOrItem(
          (customers.status === 'fulfilled' && customers.value.items.some(
            (customer) => customer.is_active && customer.name !== 'Walk-in Customer',
          )) || (products.status === 'fulfilled' && products.value.items.some((product) => product.is_active)),
        );
      }
    }
    void readProgress();
    return () => { active = false; };
  }, [id]);

  if (!state.finished) return <Navigate to="/setup" replace />;

  const gstRegistered = isGstRegistered(business);
  const inferred: Record<Task, boolean> = {
    profile: Boolean(business?.address || business?.logo_url),
    payments: Boolean(business?.upi_id || (gstRegistered && business?.gstin)),
    client: hasCustomerOrItem,
    invoice: false,
  };
  const isDone = (task: Task) => inferred[task] || Boolean(state.done[task]);
  const completed = tasks.filter(({ id: task }) => isDone(task)).length;
  const recommended = tasks.find(({ id: task }) => !isDone(task))?.id;
  const userName = user!.full_name.trim().split(/\s+/)[0];
  const company = business?.name ?? user!.business_name ?? 'your business';

  async function update(next: OnboardingState) {
    try { await saveOnboarding(id, next); setState(next); return true; }
    catch (error) { window.alert(error instanceof Error ? error.message : 'Could not save Getting Started preferences.'); return false; }
  }

  async function toggleSkip() {
    const skipWelcome = !state.skipWelcome;
    if (await update({ ...state, skipWelcome }) && skipWelcome) navigate('/admin');
  }

  return (
    <section className="onb-welcome" aria-labelledby="welcome-heading">
      <div className="onb-welcome__header">
        <div className="onb-welcome__headline">
          {business?.logo_url && <img src={business.logo_url} alt="Business logo" />}
          <div>
            <h2 id="welcome-heading">Hello, {userName}</h2>
            <p>Let’s set up <strong>{company}</strong>.</p>
            {business && <Badge tone="neutral">{gstRegistered ? 'GST registered' : 'Non-GST'}</Badge>}
          </div>
        </div>
        <button type="button" role="switch" aria-checked={Boolean(state.skipWelcome)}
          className="btn btn--secondary btn--md onb-switch-group" onClick={toggleSkip}>
          Skip to Dashboard <span className="onb-switch" aria-hidden="true"><span /></span>
        </button>
      </div>
      <div className="onb-welcome__grid">
        <div className="onb-checklist">
          <div className="onb-checklist__progress">
            <div>
              <h3>Your setup checklist</h3>
              <p id="onb-progress-label" role="status">{completed} of {tasks.length} steps completed</p>
            </div>
            <progress aria-labelledby="onb-progress-label" value={completed} max={tasks.length} />
          </div>
          <ol className="onb-task-list">
            {tasks.map(({ id: task, title: defaultTitle, description: defaultDescription, label, path, icon: Icon }) => {
              const done = isDone(task);
              const paymentsOnly = task === 'payments' && !gstRegistered;
              const title = paymentsOnly ? 'Configure payment preferences' : defaultTitle;
              const description = paymentsOnly ? 'Add a UPI address to accept payments.' : defaultDescription;
              return (
                <li key={task} className="onb-task">
                  <span className="onb-task__icon" data-done={done}>
                    {done ? <Check size={19} aria-hidden="true" /> : <Icon size={19} aria-hidden="true" />}
                  </span>
                  <div className="onb-task__main">
                    <div className="onb-task__title">
                      <h4>{title}</h4>
                      <Badge tone={done ? 'neutral' : 'warning'}>{done ? 'Completed' : 'Pending'}</Badge>
                      {task === recommended && <Badge tone="info">Recommended</Badge>}
                    </div>
                    <p>{description}</p>
                    <div className="onb-task__actions">
                      <Link to={path} className="btn btn--secondary btn--sm">{label} <ArrowRight size={14} aria-hidden="true" /></Link>
                      {!inferred[task] && <button type="button" className="onb-link"
                        aria-label={`${done ? 'Undo completion' : 'Mark done'}: ${title}`}
                        onClick={() => update({ ...state, done: { ...state.done, [task]: !done } })}>
                        {done ? 'Undo completion' : 'Mark done'}
                      </button>}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
        <aside className="onb-resources" aria-labelledby="onb-resources-title">
          <h3 id="onb-resources-title">Help & resources</h3>
          <button type="button" className="onb-resource" onClick={() => setShowTour(true)}>
            <CirclePlay size={19} aria-hidden="true" /> Quick video tour
          </button>
          <Link to="/guide" className="onb-resource"><BookOpen size={19} aria-hidden="true" /> Read the setup guide</Link>
        </aside>
      </div>
      {showTour && (
        <Modal open onClose={() => setShowTour(false)} title="Your first BillFlow invoice" size="lg">
          <video className="onb-tour" controls playsInline preload="metadata" aria-label="BillFlow setup and invoice tour">
            <source src="/onboarding-tour.mp4" type="video/mp4" />
            <track default kind="captions" src="/onboarding-tour.vtt" srcLang="en" label="English" />
          </video>
          <p className="onb-hint">The <Link className="onb-link" to="/guide">setup guide</Link> covers the same steps in text.</p>
        </Modal>
      )}
    </section>
  );
}
