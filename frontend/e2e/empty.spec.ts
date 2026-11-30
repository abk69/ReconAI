import { expect, test } from "@playwright/test";
import fs from "node:fs";

import { adminEmail, adminPassword, apiUrl, signIn, viewerEmail, viewerPassword } from "./support";

test("a fresh tenant sees empty persisted states", async ({ page }) => {
  await signIn(page, adminEmail, adminPassword);
  await page.goto("/dashboard");
  await expect(page.getByText("No authoritative invoices have been recorded.")).toBeVisible();
  await expect(page.getByText("No reconciliation exceptions have been recorded.")).toBeVisible();
  await expect(page.getByText("No risk profiles have been persisted.")).toBeVisible();
  await expect(page.getByText("No policy explanations have been stored.")).toBeVisible();
  await expect(page.getByText("No processing jobs have been recorded.")).toBeVisible();

  await page.goto("/invoices");
  await expect(page.getByText("No invoices recorded")).toBeVisible();
  await page.goto("/exceptions");
  await expect(page.getByText("No exceptions match this filter")).toBeVisible();
  await page.goto("/policies");
  await expect(page.getByText("No policies recorded")).toBeVisible();
  await page.goto("/risk");
  await expect(page.getByText("No risk profiles are stored for this filter.")).toBeVisible();
});

test("a viewer cannot upload, in the page or through the API", async ({ page }) => {
  await signIn(page, viewerEmail, viewerPassword);
  await page.goto("/documents");
  await expect(page.getByText(`${viewerEmail} · viewer`)).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload document" })).toBeDisabled();

  const pdfPath = process.env.E2E_PDF;
  test.skip(!pdfPath, "E2E_PDF is set by scripts/browser_e2e.py");
  const csrf = await page.evaluate(() => {
    const match = document.cookie.split("; ").find((item) => item.startsWith("reconai_csrf="));
    return match ? decodeURIComponent(match.slice("reconai_csrf=".length)) : "";
  });
  const denied = await page.request.post(`${apiUrl}/documents`, {
    headers: { "X-CSRF-Token": csrf },
    multipart: {
      file: {
        name: "blocked.pdf",
        mimeType: "application/pdf",
        buffer: fs.readFileSync(pdfPath ?? ""),
      },
    },
  });
  expect(denied.status()).toBe(403);
});
