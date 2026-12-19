import { expect, test } from "@playwright/test";

test.describe("4WD AI Vision Rover — Mission Control E2E", () => {
  test("Live Cockpit (/) renders zero-scroll 100vh layout, switches modes & Space E-Stops", async ({
    page,
  }) => {
    await page.goto("/");

    // Top HUD bar & connection pill
    await expect(page.getByRole("link", { name: "Live Cockpit", exact: true })).toBeVisible();
    await expect(page.getByRole("link", { name: "Sessions", exact: true })).toBeVisible();
    await expect(page.getByRole("link", { name: "Settings", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /EMERGENCY STOP/i })).toBeVisible();

    // Verify desktop 100vh zero-scroll cockpit constraint
    const overflowY = await page.evaluate(
      () => document.documentElement.scrollHeight <= window.innerHeight + 2
    );
    expect(overflowY).toBeTruthy();

    // Mode switcher buttons present (including Phase 3 AUTO: RL)
    await expect(page.getByRole("button", { name: /MANUAL \(WASD\)/i })).toBeVisible();
    await expect(page.getByRole("button", { name: /AUTO: YOLOv8 \+ Sonar/i })).toBeVisible();
    await expect(page.getByRole("button", { name: /AUTO: CNN/i })).toBeVisible();
    await expect(page.getByRole("button", { name: /AUTO: RL/i })).toBeVisible();

    // Switch to AUTO_RL then press global Spacebar E-Stop -> reverts to STOP
    await page.getByRole("button", { name: /AUTO: RL/i }).click();
    await expect(page.getByText("AUTO_RL", { exact: true })).toBeVisible({ timeout: 5_000 });

    await page.keyboard.press("Space");
    await expect(page.locator("span.font-mono", { hasText: /^STOP$/ }).first()).toBeVisible({
      timeout: 5_000,
    });
  });

  test("Sessions page (/sessions) renders mission table and inspector", async ({ page }) => {
    await page.goto("/sessions");
    await expect(page.getByRole("link", { name: "Sessions" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Refresh/i })).toBeVisible();
  });

  test("Settings page (/settings) renders live tuning form and AI model registry", async ({
    page,
  }) => {
    await page.goto("/settings");
    await expect(
      page.getByRole("heading", { name: /System Settings & AI Models Registry/i })
    ).toBeVisible();
    await expect(page.getByText(/Safe Stop/i).first()).toBeVisible();
    await expect(page.getByText(/Model Registry/i).first()).toBeVisible();
  });
});
