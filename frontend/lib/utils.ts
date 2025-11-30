import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * Format bytes to human readable format
 */
export function formatBytes(bytes: number, decimals: number = 2): string {
  if (bytes === 0) return "0 Bytes";

  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ["Bytes", "KB", "MB", "GB", "TB"];

  const i = Math.floor(Math.log(bytes) / Math.log(k));

  return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + " " + sizes[i];
}

/**
 * Format duration in milliseconds to human readable format
 */
export function formatDuration(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);

  if (hours > 0) {
    return `${hours}h ${minutes % 60}m`;
  }
  if (minutes > 0) {
    return `${minutes}m ${seconds % 60}s`;
  }
  return `${seconds}s`;
}

/**
 * Get tier color class
 */
export function getTierColor(tier: string): string {
  const tierMap: Record<string, string> = {
    tier_1: "text-emerald-600 bg-emerald-50",
    tier_2: "text-blue-600 bg-blue-50",
    tier_3: "text-amber-600 bg-amber-50",
    tier_4: "text-gray-600 bg-gray-50",
  };
  return tierMap[tier] || "text-gray-600 bg-gray-50";
}

/**
 * Get tier badge variant
 */
export function getTierBadgeVariant(
  tier: string
): "default" | "secondary" | "destructive" | "outline" {
  const variantMap: Record<string, "default" | "secondary" | "destructive" | "outline"> = {
    tier_1: "default",
    tier_2: "secondary",
    tier_3: "outline",
    tier_4: "destructive",
  };
  return variantMap[tier] || "outline";
}
