import { expect, test } from "@playwright/test";

import { adminEmail, adminPassword, signIn, uploadPdf } from "./support";

test("upload keeps processing queued until a worker is healthy", async ({ page }) => {
  const pdfPath = process.env.E2E_PDF;
  test.skip(!pdfPath, "E2E_PDF is set by scripts/browser_e2e.py");
  await signIn(page, adminEmail, adminPassword);
  await uploadPdf(page, pdfPath ?? "");
  const understand = page.getByRole("button", { name: "Understand document" });
  await expect(understand).toBeEnabled();
  await understand.click();
  await expect(page.getByText("Document processing is queued.")).toBeVisible();
  const extraction = page.getByRole("button", { name: "Request AI extraction" });
  await expect(extraction).toBeEnabled();
  await extraction.click();
  await expect(page.getByText("AI extraction is queued.")).toBeVisible();
  await expect(page.getByText(/no healthy worker is reporting/)).toBeVisible();
  await expect(page.getByText(/This page does not call the model/)).toBeVisible();
});
