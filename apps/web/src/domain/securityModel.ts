export interface SecurityDomainProfile {
  name_zh: string;
  allowed_categories: string[];
  forbidden_categories: string[];
  metrics: string[];
  baseline_requirements: string[];
  evidence_requirements: string[];
  reporting_sections: string[];
}

export interface SecurityProfileData {
  schema_version: string;
  boundary: string;
  domains: Record<string, SecurityDomainProfile>;
}

let cache: SecurityProfileData | null | undefined;

export async function loadSecurityProfiles(): Promise<SecurityProfileData | null> {
  if (cache !== undefined) return cache;
  try {
    const response = await fetch("./security-assessment.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(String(response.status));
    const data = (await response.json()) as SecurityProfileData;
    cache = data.schema_version === "security-assessment-profile-0.1" ? data : null;
  } catch {
    cache = null;
  }
  return cache;
}
