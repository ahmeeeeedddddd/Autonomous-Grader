import type { AppealItem } from "@/api";

/** Badge tone and text for an appeal: the professor's decision wins over the re-evaluation. */
export function appealBadge(ap: AppealItem) {
  if (ap.decision === "accepted") return ["success", "New grade accepted"] as const;
  if (ap.decision === "rejected") return ["neutral", "Original grade kept"] as const;
  if (ap.status === "changed") return ["warning", "Grade changed · decide"] as const;
  if (ap.status === "stable") return ["success", "Grade stable · decide"] as const;
  return ["warning", "Open"] as const;
}
