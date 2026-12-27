// AUTO-GENERATED — DO NOT EDIT
// jigspec-spec-sha256: d7f109a54792e24f12fab6ef32cdaf1e1f2e7de16a057ca64b59c5f2a4a3f870

export type OrderStatus = "pending" | "paid" | "cancelled";

export interface Order {
  id: string;
  customer_id: string;
  total: number;
  status: OrderStatus;
}

export interface CreateOrderInput {
  customer_id: string;
  total: number;
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly body: string;

  constructor(status: number, body: string) {
    super(`API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

const DEFAULT_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export async function createOrder(
  input: CreateOrderInput,
  baseUrl: string = DEFAULT_BASE_URL,
): Promise<Order> {
  const url = `${baseUrl}/orders`;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(input),
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new ApiError(response.status, errorText);
  }

  return (await response.json()) as Order;
}

export async function listOrders(
  baseUrl: string = DEFAULT_BASE_URL,
): Promise<Order[]> {
  const url = `${baseUrl}/orders`;
  const response = await fetch(url, {
    method: "GET",
    headers: {
      Accept: "application/json",
    },
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new ApiError(response.status, errorText);
  }

  return (await response.json()) as Order[];
}
