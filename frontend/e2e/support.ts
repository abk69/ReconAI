import { expect, type Page } from "@playwright/test";

export const adminEmail = process.env.E2E_ADMIN_EMAIL ?? "admin@example.com";
export const adminPassword = process.env.E2E_ADMIN_PASSWORD ?? "correct-horse-battery";
export const viewerEmail = process.env.E2E_VIEWER_EMAIL ?? "viewer@example.com";
export const viewerPassword = process.env.E2E_VIEWER_PASSWORD ?? "another-strong-pass";
export const apiUrl = process.env.E2E_API_URL ?? "http://localhost:8765";

export async function signIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  const submitted = page.waitForResponse(
    (response) => response.url().endsWith("/auth/login") && response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Sign in" }).click();
  const response = await submitted;
  if (!response.ok()) {
    throw new Error(`Login HTTP ${response.status()}: ${await response.text()}`);
  }
  const signedIn = page.getByText(`${email} ·`);
  try {
    await expect(signedIn).toBeVisible();
  } catch (error) {
    const alert = page.getByRole("alert");
    const message = (await alert.count()) > 0 ? await alert.first().innerText() : page.url();
    throw new Error(`Signed-in state missing after HTTP ${response.status()}. ${message}`, {
      cause: error,
    });
  }
}

export async function uploadPdf(page: Page, pdfPath: string): Promise<void> {
  await page.goto("/documents");
  const upload = page.getByRole("button", { name: "Upload document" });
  await expect(upload).toBeEnabled();
  await upload.click();
  await page.locator("input[type=file]").setInputFiles(pdfPath);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByRole("link", { name: "Open document" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
}
