// AUTO-GENERATED — DO NOT EDIT
// jigspec-spec-sha256: 70782e6ae13164d24dc9ab5216100053f1ae3bf50e8221c4512b7af0b8294857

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

export interface RequestOptions {
  headers?: Record<string, string>;
  credentials?: RequestCredentials;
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
  options?: RequestOptions,
): Promise<Order> {
  const url = `${baseUrl}/orders`;
  const response = await fetch(url, {
    method: "POST",
    credentials: options?.credentials,
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(options?.headers ?? {}),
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
  options?: RequestOptions,
): Promise<Order[]> {
  const url = `${baseUrl}/orders`;
  const response = await fetch(url, {
    method: "GET",
    credentials: options?.credentials,
    headers: {
      Accept: "application/json",
      ...(options?.headers ?? {}),
    },
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new ApiError(response.status, errorText);
  }

  return (await response.json()) as Order[];
}
