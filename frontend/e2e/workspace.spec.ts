import { expect, test } from "@playwright/test";

import { adminEmail, adminPassword, signIn, uploadPdf } from "./support";

// Approval by one browser user and execution by another is not run here.
// The live server has no deterministic planner, so that path stays on the API
// golden-path test. Permanent job failure is covered by the PostgreSQL worker tests.

test("understand, review, and promote a purchase order", async ({ page }) => {
  const pdfPath = process.env.E2E_PDF_REVIEW;
  test.skip(!pdfPath, "E2E_PDF_REVIEW is set by scripts/browser_e2e.py");
  await signIn(page, adminEmail, adminPassword);
  await uploadPdf(page, pdfPath ?? "");

  const understand = page.getByRole("button", { name: "Understand document" });
  await expect(understand).toBeEnabled();
  await understand.click();
  await expect(page.getByText("Document processing is succeeded.")).toBeVisible({ timeout: 45_000 });
  const extraction = page.getByRole("button", { name: "Request AI extraction" });
  await expect(extraction).toBeEnabled();
  await extraction.click();
  await expect(page.getByText("AI extraction is succeeded.")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText(/not an invoice, purchase order, or goods receipt/)).toBeVisible();

  await page.getByRole("button", { name: "Request review" }).click();
  await page.getByRole("link", { name: "Review extraction" }).click();
  await page.getByRole("button", { name: "Approve extraction" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve extraction" }).click();
  await page.getByRole("button", { name: "Promote to procurement record" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Promote extraction" }).click();
  await expect(page.getByText(/Promoted as/)).toBeVisible();

  await page.goto("/purchase-orders");
  await page.getByRole("link", { name: "PO-5001" }).click();
  await expect(page.getByRole("heading", { name: "PO-5001" })).toBeVisible();
});
