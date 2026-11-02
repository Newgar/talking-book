import type { AdminUser } from "@/api/admin/types";

export interface LoginRequest {
  username: string;
  password: string;
}

export interface LoginResult {
  token: string;
  token_type?: string;
  user?: AdminUser | null;
}
