import { type FormEvent, useEffect, useState } from "react";
import {
  ApiError,
  type Order,
  createOrder,
  listOrders,
} from "./generated/api/orders";

export function App() {
  const [orders, setOrders] = useState<Order[]>([]);
  const [customerId, setCustomerId] = useState("cust-001");
  const [total, setTotal] = useState("49.90");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let active = true;
    listOrders()
      .then((data) => {
        if (active) setOrders(data);
      })
      .catch(() => {
        if (active) setError("Could not reach backend API.");
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    const parsedTotal = Number(total);
    if (!Number.isFinite(parsedTotal) || parsedTotal <= 0) {
      setError("Total must be a number greater than 0.");
      return;
    }

    setSubmitting(true);
    try {
      const created = await createOrder({
        customer_id: customerId.trim(),
        total: parsedTotal,
      });
      setOrders((prev) => [created, ...prev]);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`Request failed with HTTP ${err.status}.`);
      } else {
        setError("Unexpected network error while creating order.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", maxWidth: 640, margin: "2rem auto" }}>
      <h1>jigspec Orders</h1>
      <p>Typed client generated from <code>specs/orders.spec.yaml</code>.</p>

      <form onSubmit={handleSubmit} style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
        <input
          aria-label="Customer ID"
          type="text"
          value={customerId}
          onChange={(e) => setCustomerId(e.target.value)}
          required
          maxLength={64}
          placeholder="Customer ID"
        />
        <input
          aria-label="Total"
          type="number"
          step="0.01"
          min="0.01"
          value={total}
          onChange={(e) => setTotal(e.target.value)}
          required
          placeholder="Total"
        />
        <button type="submit" disabled={submitting}>
          {submitting ? "Creating..." : "Create Order"}
        </button>
      </form>

      {error && (
        <p role="alert" style={{ color: "#b91c1c" }}>
          {error}
        </p>
      )}

      <ul>
        {orders.map((order) => (
          <li key={order.id}>
            <strong>{order.customer_id}</strong> — ${order.total.toFixed(2)} ({order.status})
          </li>
        ))}
      </ul>
    </main>
  );
}
