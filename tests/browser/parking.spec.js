import { test, expect } from "@playwright/test";
const user = {
  id: "11111111-1111-4111-8111-111111111111",
  email: "driver@example.test",
};
const profile = {
  ...user,
  username: "driver",
  full_name: "Driver",
  role: "user",
  notify_email: false,
  alert_email: "",
  watched_slot: "ALL",
};
async function setup(page, role = "user") {
  let reserved = false,
    failReserve = false;
  const requests = [];
  let loggedIn = false;
  const physical = ["A01", "A02", "A03", "A04"].map((id) => ({
    id,
    status: "EMPTY",
    occupied: false,
    chargePower: 0,
    tempC: 25,
  }));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let body = {};
    if (path === "/api/auth/login") loggedIn = true;
    if (path === "/api/auth/login")
      body = {
        access_token: "test-token",
        user,
      };
    else if (path === "/api/profile") body = { profile: { ...profile, role } };
    else if (path === "/api/auth/refresh")
      return route.fulfill({
        status: 401,
        json: { error: "No active session" },
      });
    else if (path === "/api/auth/sessions") body = { data: [] };
    else if (path === "/api/state")
      body = {
        online: loggedIn,
        receivedAt: loggedIn ? Date.now() : null,
        payload: loggedIn ? { slots: physical } : null,
      };
    else if (path === "/api/parking/bootstrap")
      body = {
        slots: physical.map((s) => ({
          id: s.id,
          reserved: s.id === "A01" && reserved,
          reservedByMe: s.id === "A01" && reserved,
          hasSession: false,
          sessionByMe: false,
        })),
        sessions: [],
        commands: [],
        device: { online: true, payload: { slots: physical } },
      };
    else if (path === "/api/parking/reserve") {
      requests.push(route.request().postDataJSON());
      if (failReserve) {
        failReserve = false;
        return route.fulfill({
          status: 503,
          json: { error: "Kết nối bị gián đoạn" },
        });
      }
      reserved = true;
      body = { slotId: "A01", status: "RESERVED" };
    } else if (path === "/api/parking/cancel-reservation") {
      reserved = false;
      body = { slotId: "A01", status: "CANCELLED" };
    } else
      return route.fulfill({
        status: 404,
        json: { error: "Unknown test endpoint" },
      });
    return route.fulfill({ json: body });
  });
  return {
    requests,
    failNextReservation() {
      failReserve = true;
    },
  };
}
async function login(page) {
  await page.goto("/login");
  await page
    .getByLabel("Tên đăng nhập hoặc Email", { exact: true })
    .fill(user.email);
  await page.getByLabel("Mật khẩu").fill("example-password");
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
  await expect(page).toHaveURL("/parking");
}
test("dashboard displays four slots without inventing device data", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/");
  await expect(page.locator("#bays-grid .bay-card")).toHaveCount(4);
  await expect(
    page.getByText("Chưa có kết nối thiết bị trực tuyến"),
  ).toBeVisible();
});
test("guest is redirected to login before parking actions", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/parking");
  await expect(page).toHaveURL("/login");
  await expect(
    page.getByRole("button", { name: "Đăng nhập", exact: true }),
  ).toBeVisible();
});
test("driver can reserve and cancel a slot", async ({ page }) => {
  const fixture = await setup(page);
  await login(page);
  const slot = page.locator("#bay-detail-panel");
  await page.getByRole("option", { name: /^Ô A01/ }).click();
  await slot.getByRole("button", { name: "Đặt chỗ", exact: true }).click();
  await expect(slot.getByText("Bạn đã đặt chỗ")).toBeVisible();
  expect(fixture.requests[0].requestId).toMatch(/^[0-9a-f-]{36}$/);
  await slot.getByRole("button", { name: "Hủy đặt chỗ" }).click();
  await expect(
    slot.getByRole("button", { name: "Đặt chỗ", exact: true }),
  ).toBeVisible();
});
test("retry preserves request id after network failure", async ({ page }) => {
  const fixture = await setup(page);
  fixture.failNextReservation();
  await login(page);
  const slot = page.locator("#bay-detail-panel");
  await page.getByRole("option", { name: /^Ô A01/ }).click();
  await slot.getByRole("button", { name: "Đặt chỗ", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Kết nối bị gián đoạn");
  await slot.getByRole("button", { name: "Đặt chỗ", exact: true }).click();
  await expect(slot.getByText("Bạn đã đặt chỗ")).toBeVisible();
  expect(fixture.requests).toHaveLength(2);
  expect(fixture.requests[0].requestId).toBe(fixture.requests[1].requestId);
});
test("driver cannot open administrator controls", async ({ page }) => {
  await setup(page);
  await login(page);
  await expect(
    page.getByRole("link", { name: "Điều khiển", exact: true }),
  ).toHaveCount(0);
  await page.evaluate(() => {
    history.pushState(null, "", "/control");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(
    page.getByText("Trang này yêu cầu tài khoản quản trị."),
  ).toBeVisible();
});
test("parallel expired requests refresh the session once", async ({ page }) => {
  await setup(page);
  await login(page);
  let refreshes = 0;
  await page.route("**/api/auth/refresh", async (route) => {
    refreshes++;
    await new Promise((r) => setTimeout(r, 40));
    return route.fulfill({
      json: { access_token: "new-token", token_type: "Bearer" },
    });
  });
  await page.route("**/api/profile", (route) =>
    route.request().headers().authorization === "Bearer new-token"
      ? route.fulfill({ json: { profile } })
      : route.fulfill({ status: 401, json: { error: "Expired" } }),
  );
  const results = await page.evaluate(async () => {
    const { api } = await import("/src/views/services/api.js");
    return Promise.all([api("/profile"), api("/profile")]);
  });
  expect(refreshes).toBe(1);
  expect(results).toHaveLength(2);
});

test("React and Express are served by the same application", async ({
  page,
}) => {
  const response = await page.request.get("/api/health");
  expect(response.ok()).toBe(true);
  expect((await response.json()).ok).toBe(true);
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Bãi đỗ", exact: true }),
  ).toBeVisible();
  await expect(page.locator("#bays-grid .bay-card")).toHaveCount(4);
  expect(new URL(page.url()).port).toBe("3001");
});

test("signup submits matching password confirmation and shows email message", async ({
  page,
}) => {
  await setup(page);
  let payload;
  await page.route("**/api/auth/signup", (route) => {
    payload = route.request().postDataJSON();
    return route.fulfill({
      status: 201,
      json: { message: "Kiểm tra email xác nhận." },
    });
  });
  await page.goto("/signup");
  await page.getByLabel("Họ và tên").fill("Nguyễn Văn A");
  await page
    .getByLabel("Tên đăng nhập hoặc Email", { exact: true })
    .fill(user.email);
  await page.getByLabel("Mật khẩu", { exact: true }).fill("password123");
  await page
    .getByLabel("Nhập lại mật khẩu", { exact: true })
    .fill("password123");
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Kiểm tra email xác nhận.");
  expect(payload.full_name).toBe("Nguyễn Văn A");
  expect(payload.confirm_password).toBe(payload.password);
});
test("recovery callback removes credentials from URL and opens password form", async ({
  page,
}) => {
  await setup(page);
  await page.route("**/api/auth/callback", (route) =>
    route.fulfill({
      json: {
        access_token: "recovery-access",
        user,
      },
    }),
  );
  await page.route("**/api/auth/password", (route) =>
    route.fulfill({
      json: { access_token: "new-access", token_type: "Bearer" },
    }),
  );
  await page.goto(
    "/auth/callback#access_token=recovery-access&refresh_token=recovery-refresh&type=recovery",
  );
  await expect(page).toHaveURL("/password");
  expect(page.url()).not.toContain("recovery-access");
  await page.getByLabel("Mật khẩu mới").fill("newpassword123");
  await page.getByLabel("Nhập lại mật khẩu").fill("newpassword123");
  await page.getByRole("button", { name: "Lưu mật khẩu" }).click();
  await expect(page).toHaveURL("/profile");
});
test("administrator can filter history and download CSV", async ({ page }) => {
  await setup(page, "admin");
  let query;
  await page.route("**/api/safety**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/export"))
      return route.fulfill({
        contentType: "text/csv",
        body: "message\r\nGas alarm",
      });
    query = url.searchParams;
    return route.fulfill({
      json: {
        data: [
          {
            id: 1,
            created_at: "2026-12-16T12:00:00Z",
            slot_id: "A01",
            severity: "CRITICAL",
            event_type: "GAS",
            message: "Gas alarm",
          },
        ],
        total: 1,
        limit: 25,
        offset: 0,
      },
    });
  });
  await login(page);
  await page.getByRole("link", { name: "An toàn", exact: true }).click();
  await page.getByLabel("Từ khóa", { exact: true }).fill("(gas)");
  await page
    .getByRole("combobox", { name: "Ô đỗ", exact: true })
    .selectOption("A01");
  await page.getByRole("button", { name: "Tìm kiếm", exact: true }).click();
  await expect.poll(() => query?.get("q")).toBe("(gas)");
  expect(query.get("slotId")).toBe("A01");
  const download = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Xuất CSV (tối đa 1.000 dòng)" })
    .click();
  expect((await download).suggestedFilename()).toBe("sepcs-safety.csv");
});
test("alerts can be marked read and map renders the four bays", async ({
  page,
}) => {
  await setup(page);
  let read = false;
  await page.route("**/api/alerts", (route) =>
    route.fulfill({
      json: {
        data: [
          {
            id: "1",
            created_at: "2026-12-16T12:00:00Z",
            slot_id: "A01",
            severity: "WARN",
            message: "Kiểm tra nhiệt độ",
            read_at: read ? "2026-12-16T12:01:00Z" : null,
          },
        ],
      },
    }),
  );
  await page.route("**/api/alerts/read", (route) => {
    read = true;
    return route.fulfill({ json: { ok: true } });
  });
  await login(page);
  await page
    .getByRole("link", { name: "Thông báo sự cố", exact: true })
    .click();
  await page.getByRole("button", { name: "Đánh dấu đã đọc" }).click();
  await expect(
    page.getByRole("button", { name: "Đánh dấu đã đọc" }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Bãi đỗ", exact: true }).first().click();
  await expect(
    page.getByRole("listbox", { name: "4 ô đỗ song song A01 đến A04" }),
  ).toBeVisible();
});

test("administrator can change a user role", async ({ page }) => {
  await setup(page, "admin");
  let role = "user",
    submitted;
  const id = "22222222-2222-4222-8222-222222222222";
  await page.route("**/api/users?*", (route) =>
    route.fulfill({
      json: {
        data: [
          { id, email: "other@example.test", full_name: "Other User", role },
        ],
      },
    }),
  );
  await page.route("**/api/users/role", (route) => {
    submitted = route.request().postDataJSON();
    role = submitted.role;
    return route.fulfill({ json: { ok: true } });
  });
  await login(page);
  await page.getByRole("link", { name: "Tài khoản", exact: true }).click();
  await page
    .getByRole("button", { name: "Cấp quyền quản trị", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Chuyển thành người dùng", exact: true }),
  ).toBeVisible();
  expect(submitted).toEqual({ userId: id, role: "admin" });
});
test("administrator can record a command review without sending a new command", async ({
  page,
}) => {
  await setup(page, "admin");
  let state = "UNKNOWN",
    submitted;
  const id = "33333333-3333-4333-8333-333333333333";
  await page.route("**/api/commands", (route) =>
    route.fulfill({
      json: {
        data: [
          {
            id,
            created_at: "2026-12-16T12:00:00Z",
            payload: { slotId: "A01", pillarState: "STOP" },
            dispatch_state: state,
          },
        ],
      },
    }),
  );
  await page.route("**/api/commands/review", (route) => {
    submitted = route.request().postDataJSON();
    state = "REVIEWED";
    return route.fulfill({ json: { data: { id, dispatch_state: state } } });
  });
  await login(page);
  await page.getByRole("link", { name: "Đối chiếu lệnh", exact: true }).click();
  await page.getByLabel("Ghi chú đối chiếu").fill("Đã kiểm tra tại ô đỗ");
  await page.getByRole("button", { name: "Đối chiếu và đóng lệnh" }).click();
  await expect(
    page.getByRole("button", { name: "Đối chiếu và đóng lệnh" }),
  ).toHaveCount(0);
  expect(submitted.commandId).toBe(id);
  expect(submitted.expected).toBe("UNKNOWN");
});

test("HttpOnly refresh cookie restores login after reloading a protected page", async ({
  page,
}) => {
  await setup(page);
  let refreshes = 0;
  await page.route("**/api/auth/login", (route) =>
    route.fulfill({
      headers: {
        "Set-Cookie":
          "sepcs_refresh=browser-test; Path=/api/auth; HttpOnly; SameSite=Lax",
      },
      json: {
        access_token: "node-access-in-memory",
        token_type: "Bearer",
        user,
      },
    }),
  );
  await page.route("**/api/auth/refresh", (route) => {
    if (
      !route.request().headers().cookie?.includes("sepcs_refresh=browser-test")
    )
      return route.fulfill({ status: 401, json: { error: "No session" } });
    refreshes++;
    return route.fulfill({
      json: {
        access_token: "node-access-restored",
        token_type: "Bearer",
        user,
      },
    });
  });
  await login(page);
  expect(await page.evaluate(() => document.cookie)).not.toContain(
    "sepcs_refresh",
  );
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Bãi đỗ", exact: true }),
  ).toBeVisible();
  await expect(page).toHaveURL("/parking");
  expect(refreshes).toBe(1);
  const stored = await page.evaluate(async () => {
    const { getSession } = await import("/src/views/services/api.js");
    return {
      session: getSession(),
      localStorage: JSON.stringify({ ...localStorage }),
      sessionStorage: JSON.stringify({ ...sessionStorage }),
    };
  });
  expect(stored.session.access_token).toBe("node-access-restored");
  expect(stored.session.refresh_token).toBeUndefined();
  expect(stored.localStorage).not.toContain("node-access-restored");
  expect(stored.sessionStorage).not.toContain("node-access-restored");
});
test("logout clears the cookie and a later reload stays logged out", async ({
  page,
}) => {
  await setup(page);
  let submitted;
  await page.route("**/api/auth/login", (route) =>
    route.fulfill({
      headers: {
        "Set-Cookie":
          "sepcs_refresh=browser-test; Path=/api/auth; HttpOnly; SameSite=Lax",
      },
      json: { access_token: "node-access", user },
    }),
  );
  await page.route("**/api/auth/refresh", (route) =>
    route.request().headers().cookie?.includes("sepcs_refresh=browser-test")
      ? route.fulfill({ json: { access_token: "restored-access", user } })
      : route.fulfill({ status: 401, json: { error: "No session" } }),
  );
  await page.route("**/api/auth/logout", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({
      headers: {
        "Set-Cookie":
          "sepcs_refresh=; Path=/api/auth; HttpOnly; SameSite=Lax; Max-Age=0",
      },
      json: { ok: true },
    });
  });
  await login(page);
  await page.getByRole("button", { name: "Đăng xuất", exact: true }).click();
  await expect(page).toHaveURL("/login");
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Đăng nhập", exact: true }),
  ).toBeVisible();
  expect(submitted).toEqual({});
  expect(
    (await page.context().cookies()).some((c) => c.name === "sepcs_refresh"),
  ).toBe(false);
});
test("temporary session restoration errors can be retried without losing the page", async ({
  page,
}) => {
  await setup(page);
  let available = false;
  await page.route("**/api/auth/refresh", (route) =>
    available
      ? route.fulfill({ json: { access_token: "restored-access", user } })
      : route.fulfill({
          status: 503,
          json: { error: "Database chưa sẵn sàng" },
        }),
  );
  await page.goto("/parking");
  await expect(page.getByRole("alert")).toHaveText("Database chưa sẵn sàng");
  await expect(page).toHaveURL("/parking");
  available = true;
  await page.getByRole("button", { name: "Thử lại kết nối" }).click();
  await expect(
    page.getByRole("heading", { name: "Bãi đỗ", exact: true }),
  ).toBeVisible();
});
test("the user can revoke their current session from the profile", async ({
  page,
}) => {
  await setup(page);
  const id = "44444444-4444-4444-8444-444444444444";
  let submitted;
  await page.route("**/api/auth/sessions", (route) =>
    route.fulfill({
      json: {
        data: [
          {
            id,
            current: true,
            created_at: "2026-12-16T12:00:00Z",
            expires_at: "2026-12-23T12:00:00Z",
          },
        ],
      },
    }),
  );
  await page.route("**/api/auth/revoke-session", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({ json: { ok: true, current: true } });
  });
  await login(page);
  await page.getByRole("link", { name: "Hồ sơ", exact: true }).click();
  await expect(page.getByText("Phiên hiện tại", { exact: true })).toBeVisible();
  await page
    .getByRole("button", { name: "Đăng xuất phiên", exact: true })
    .click();
  await expect(page).toHaveURL("/login");
  expect(submitted.sessionId).toBe(id);
});

test("refresh never retries an old account request under another account", async ({
  page,
}) => {
  await setup(page);
  await login(page);
  let profileRequests = 0;
  await page.route("**/api/profile", (route) => {
    profileRequests++;
    return route.fulfill({ status: 401, json: { error: "Expired" } });
  });
  await page.route("**/api/auth/refresh", (route) =>
    route.fulfill({
      json: {
        access_token: "other-account-access",
        user: {
          id: "22222222-2222-4222-8222-222222222222",
          email: "other@example.test",
        },
      },
    }),
  );
  const result = await page.evaluate(async () => {
    const { api, getSession } = await import("/src/views/services/api.js");
    try {
      await api("/profile");
      return { failed: false };
    } catch (error) {
      return { failed: true, status: error.status, session: getSession() };
    }
  });
  expect(result.failed).toBe(true);
  expect(result.status).toBe(401);
  expect(result.session).toBe(null);
  expect(profileRequests).toBe(1);
});

test("original dark layout, horizontal navigation and theme survive reload", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/");
  await expect(page.locator(".topbar .nav-tabs")).toBeVisible();
  await expect(page.locator(".bays-parallel .bay-card")).toHaveCount(4);
  expect(
    await page
      .locator("body")
      .evaluate((el) => getComputedStyle(el).backgroundColor),
  ).toBe("rgb(0, 0, 0)");
  await page
    .getByRole("button", { name: "Chuyển giao diện Sáng / Tối" })
    .click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page
    .getByRole("link", { name: "Giới thiệu", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("heading", { name: "Quy trình Đỗ & Sạc An toàn 3 Bước" }),
  ).toBeVisible();
});
test("original mobile carousel selects the fourth bay without overflowing", async ({
  page,
}) => {
  await setup(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("tab", { name: "4", exact: true }).click();
  await expect(page.locator("#sel-title")).toHaveText("Ô A04");
  await expect(page.getByRole("option", { name: /^Ô A04/ })).toBeInViewport();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "Mở menu điều hướng" }).click();
  await expect(page.locator("#mobile-drawer")).toHaveAttribute(
    "aria-hidden",
    "false",
  );
  await page.keyboard.press("Escape");
  await expect(page.locator("#mobile-drawer")).toHaveAttribute(
    "aria-hidden",
    "true",
  );
});
test("original actuator controls send the exact firmware protocol", async ({
  page,
}) => {
  await setup(page, "admin");
  let body;
  await page.route("**/api/state", (r) =>
    r.fulfill({
      json: {
        online: true,
        payload: {
          slots: [],
          actuators: {
            gate: "CLOSED",
            relay: "OFF",
            fanLevel: 25,
            buzzer: "OFF",
          },
        },
      },
    }),
  );
  await page.route("**/api/control", (r) => {
    body = r.request().postDataJSON();
    return r.fulfill({
      json: { message: "Đã gửi lệnh", commandId: "test-command" },
    });
  });
  await login(page);
  await page
    .getByRole("link", { name: "Điều khiển", exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "Mở barie", exact: true }).click();
  await expect.poll(() => body).toEqual({ gate: "OPEN" });
  await page.getByRole("button", { name: "75%", exact: true }).click();
  await expect.poll(() => body).toEqual({ fanLevel: 75 });
  await page.getByRole("button", { name: "Bật còi", exact: true }).click();
  await expect.poll(() => body).toEqual({ buzzer: "ON" });
});
test("simulation stays local and never sends a physical command", async ({
  page,
}) => {
  await setup(page, "admin");
  let commands = 0;
  await page.route("**/api/control", (r) => {
    commands++;
    return r.fulfill({ json: {} });
  });
  await login(page);
  await page
    .getByRole("link", { name: "Mô phỏng", exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "Ô 2", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Ô 2", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Đỗ đúng", exact: true }).click();
  await page.getByRole("button", { name: "Cắm dây sạc", exact: true }).click();
  await page.getByRole("button", { name: "Nguy cơ cháy", exact: true }).click();
  await expect(page.locator("#sim-io-prio")).toHaveText("P0");
  await expect(page.locator("#sim-pccc-banner")).toBeVisible();
  expect(commands).toBe(0);
});

async function fillSignup(page, confirmation = "password123") {
  await page.goto("/signup");
  await page.getByLabel("Họ và tên").fill("Nguyễn Văn A");
  await page
    .getByLabel("Tên đăng nhập hoặc Email", { exact: true })
    .fill(user.email);
  await page.getByLabel("Mật khẩu", { exact: true }).fill("password123");
  await page
    .getByLabel("Nhập lại mật khẩu", { exact: true })
    .fill(confirmation);
}
test("signup shows a Notyf success toast above the dialog", async ({
  page,
}) => {
  await setup(page);
  await page.route("**/api/auth/signup", (r) =>
    r.fulfill({ status: 201, json: { message: "Kiểm tra email xác nhận." } }),
  );
  await fillSignup(page);
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  const toast = page.locator(".notyf__toast--success");
  await expect(toast).toBeVisible();
  await expect(toast).toContainText("Kiểm tra email xác nhận.");
  expect(
    await toast.evaluate((el) => {
      const r = el.getBoundingClientRect();
      return el.contains(
        document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2),
      );
    }),
  ).toBe(true);
});
test("signup reports validation and server failure without losing fields", async ({
  page,
}) => {
  await setup(page);
  let requests = 0;
  await page.route("**/api/auth/signup", (r) => {
    requests++;
    return r.fulfill({
      status: 503,
      json: { error: "Chưa cấu hình khóa JWT" },
    });
  });
  await fillSignup(page, "different");
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page.locator(".notyf__toast--error").last()).toContainText(
    "Mật khẩu nhập lại chưa khớp",
  );
  expect(requests).toBe(0);
  await page
    .getByLabel("Nhập lại mật khẩu", { exact: true })
    .fill("password123");
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page.locator("form [role=alert]")).toHaveText(
    "Chưa cấu hình khóa JWT",
  );
  await expect(page.locator(".notyf__toast--error").last()).toContainText(
    "Chưa cấu hình khóa JWT",
  );
  await expect(
    page.getByLabel("Tên đăng nhập hoặc Email", { exact: true }),
  ).toHaveValue(user.email);
  await expect(
    page.getByRole("button", { name: "Đăng ký", exact: true }),
  ).toBeEnabled();
});
test("signup displays pending state and prevents duplicate submissions", async ({
  page,
}) => {
  await setup(page);
  let requests = 0,
    release;
  const hold = new Promise((r) => {
    release = r;
  });
  await page.route("**/api/auth/signup", async (r) => {
    requests++;
    await hold;
    await r.fulfill({ status: 201, json: { message: "Kiểm tra email." } });
  });
  await fillSignup(page);
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Đang đăng ký…", exact: true }),
  ).toBeDisabled();
  await page.locator("form").evaluate((form) => {
    form.requestSubmit();
    form.requestSubmit();
  });
  expect(requests).toBe(1);
  release();
  await expect(page.locator(".notyf__toast--success")).toBeVisible();
  expect(requests).toBe(1);
});
test("signup network errors and timeout restore the submit button", async ({
  page,
}) => {
  await setup(page);
  await page.route("**/api/auth/signup", (r) => r.abort("failed"));
  await fillSignup(page);
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page.locator(".notyf__toast--error").last()).toContainText(
    "Không kết nối được máy chủ",
  );
  await expect(
    page.getByRole("button", { name: "Đăng ký", exact: true }),
  ).toBeEnabled();
  await page.clock.install();
  let release;
  const hold = new Promise((r) => {
    release = r;
  });
  await page.route("**/api/auth/signup", async (r) => {
    await hold;
    await r.fulfill({ status: 201, json: { message: "OK" } }).catch(() => {});
  });
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Đang đăng ký…", exact: true }),
  ).toBeDisabled();
  await page.clock.fastForward(21000);
  await expect(page.locator("form [role=alert]")).toContainText(
    "Máy chủ phản hồi quá lâu",
  );
  await expect(
    page.getByRole("button", { name: "Đăng ký", exact: true }),
  ).toBeEnabled();
  release();
});
test("Notyf treats server messages as text instead of executing HTML", async ({
  page,
}) => {
  await setup(page);
  const message = '<img src=x onerror="window.toastInjected=true">';
  await page.route("**/api/auth/signup", (r) =>
    r.fulfill({ status: 400, json: { error: message } }),
  );
  await fillSignup(page);
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page.locator(".notyf__message").last()).toHaveText(message);
  await expect(page.locator(".notyf__message img")).toHaveCount(0);
  expect(await page.evaluate(() => window.toastInjected)).toBeUndefined();
});
test("signup auto-login keeps its success toast after navigation", async ({
  page,
}) => {
  await setup(page);
  await page.route("**/api/auth/signup", (r) =>
    r.fulfill({ status: 201, json: { access_token: "signup-token", user } }),
  );
  await fillSignup(page);
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page).toHaveURL("/parking");
  await expect(page.locator(".notyf__toast--success")).toContainText(
    "Đăng ký thành công",
  );
});

test("signup and login accept a username without @", async ({ page }) => {
  await setup(page);
  let signup, login;
  await page.route("**/api/auth/signup", (r) => {
    signup = r.request().postDataJSON();
    return r.fulfill({
      status: 201,
      json: { message: "Đã tiếp nhận đăng ký." },
    });
  });
  await fillSignup(page);
  await page
    .getByLabel("Tên đăng nhập hoặc Email", { exact: true })
    .fill("admin");
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page.locator(".notyf__toast--success")).toBeVisible();
  expect(signup.email).toBe("admin");
  await page.route("**/api/auth/login", (r) => {
    login = r.request().postDataJSON();
    return r.fulfill({ json: { access_token: "test-token", user } });
  });
  await page.goto("/login");
  await page
    .getByLabel("Tên đăng nhập hoặc Email", { exact: true })
    .fill("admin");
  await page.getByLabel("Mật khẩu", { exact: true }).fill("password123");
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
  await expect(page).toHaveURL("/parking");
  expect(login.email).toBe("admin");
});

test("repeated signup reports a verified existing-account login", async ({
  page,
}) => {
  await setup(page);
  await page.route("**/api/auth/signup", (r) =>
    r.fulfill({
      json: {
        access_token: "node-token",
        user,
        message:
          "Tài khoản đã tồn tại. Bạn đã được đăng nhập bằng mật khẩu vừa xác thực.",
      },
    }),
  );
  await fillSignup(page);
  await page.getByRole("button", { name: "Đăng ký", exact: true }).click();
  await expect(page).toHaveURL("/parking");
  await expect(page.locator(".notyf__toast--success")).toContainText(
    "Tài khoản đã tồn tại",
  );
});

test("database setup failures preserve live hardware readings and block mutations", async ({
  page,
}) => {
  await setup(page);
  const slots = ["A01", "A02", "A03", "A04"].map((id) => ({
    id,
    status: "EMPTY",
    occupied: false,
    chargePower: 0,
    tempC: 42,
    tempOk: true,
    ultraOk: true,
    alignment: "NONE",
    cable: "NONE",
  }));
  Object.assign(slots[0], {
    status: "CHARGING",
    occupied: true,
    chargePower: 40,
    alignment: "ALIGNED",
    cable: "CONNECTED",
  });
  await page.route("**/api/state", (r) =>
    r.fulfill({
      json: {
        online: true,
        receivedAt: Date.now(),
        payload: {
          state: "WARNING",
          slots,
          gas_pct: 45,
          temperature: 42,
          actuators: { fanLevel: 50, gate: "OPEN" },
        },
      },
    }),
  );
  let failed = true,
    actions = 0;
  await page.route("**/api/parking/bootstrap", (r) =>
    failed
      ? r.fulfill({
          status: 503,
          json: {
            error:
              "Database bãi đỗ chưa được cài đầy đủ. Chạy database/INSTALL.sql.",
          },
        })
      : r.fulfill({
          json: {
            slots: slots.map((s) => ({ id: s.id })),
            commands: [],
            sessions: [],
          },
        }),
  );
  await page.route("**/api/parking/reserve", (r) => {
    actions++;
    return r.fulfill({ json: {} });
  });
  await login(page);
  await expect(page.locator("#pk-gas")).toHaveText("45%");
  await expect(page.locator("#pk-fan")).toHaveText("50%");
  await page.getByRole("option", { name: /^Ô A01/ }).click();
  await expect(page.locator("#sel-power-val")).toHaveText("40% PWM");
  await expect(page.locator("#sel-cam")).toContainText("CONNECTED");
  await expect(
    page.getByRole("button", { name: "Đặt chỗ", exact: true }),
  ).toBeDisabled();
  expect(actions).toBe(0);
  failed = false;
  await page.getByRole("button", { name: "Thử lại", exact: true }).click();
  await expect(page.getByText("Bạn chưa gửi lệnh nào.")).toBeVisible();
});
test("safety screen reads firmware state and gas_pct fields", async ({
  page,
}) => {
  await setup(page, "admin");
  await page.route("**/api/state", (r) =>
    r.fulfill({
      json: {
        online: true,
        receivedAt: Date.now(),
        payload: {
          state: "WARNING",
          gas_pct: 45,
          temperature: 42,
          slots: [],
          actuators: { fanLevel: 50 },
        },
      },
    }),
  );
  await page.route("**/api/safety?*", (r) =>
    r.fulfill({ json: { data: [], total: 0 } }),
  );
  await login(page);
  await page
    .getByRole("link", { name: "An toàn", exact: true })
    .first()
    .click();
  await expect(page.locator("#saf-state-badge")).toHaveText("WARNING");
  await expect(page.locator("#saf-gas-reading")).toHaveText("45 %");
});
for (const kind of ["profile", "password"]) {
  test(`a pending ${kind} response cannot restore a logged-out session`, async ({
    page,
  }) => {
    await setup(page);
    let release,
      submitted = false;
    const hold = new Promise((r) => (release = r));
    await page.route(
      kind === "profile" ? "**/api/profile" : "**/api/auth/password",
      async (r) => {
        if (r.request().method() === "GET")
          return r.fulfill({ json: { profile } });
        submitted = true;
        await hold;
        return r.fulfill({
          json:
            kind === "profile"
              ? { profile }
              : { access_token: "changed-token", user },
        });
      },
    );
    await login(page);
    await page
      .getByRole("link", { name: "Hồ sơ", exact: true })
      .first()
      .click();
    if (kind === "password") {
      await page
        .getByRole("link", { name: "Đổi mật khẩu", exact: true })
        .click();
      await page
        .getByLabel("Mật khẩu mới", { exact: true })
        .fill("new-password123");
      await page
        .getByLabel("Nhập lại mật khẩu", { exact: true })
        .fill("new-password123");
    }
    const response = page.waitForResponse(
      (r) =>
        r
          .url()
          .endsWith(
            kind === "profile" ? "/api/profile" : "/api/auth/password",
          ) && r.request().method() !== "GET",
    );
    await page
      .getByRole("button", {
        name: kind === "profile" ? "Lưu hồ sơ" : "Lưu mật khẩu",
        exact: true,
      })
      .click();
    await expect.poll(() => submitted).toBe(true);
    await page.evaluate(async () => {
      (await import("/src/views/services/api.js")).setSession(null);
    });
    release();
    await (await response).finished();
    await page.evaluate(
      () =>
        new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        ),
    );
    expect(
      await page.evaluate(async () =>
        (await import("/src/views/services/api.js")).getSession(),
      ),
    ).toBeNull();
  });
}

test("stale telemetry cannot leave parking actions enabled", async ({
  page,
}) => {
  await setup(page);
  let stale = false;
  const slots = ["A01", "A02", "A03", "A04"].map((id) => ({
    id,
    status: "EMPTY",
    occupied: false,
    chargePower: 0,
    tempC: 25,
  }));
  await page.route("**/api/state", (r) =>
    r.fulfill({
      json: {
        online: true,
        receivedAt: Date.now() - (stale ? 20000 : 0),
        payload: { slots },
      },
    }),
  );
  await login(page);
  await page.getByRole("option", { name: /^Ô A01/ }).click();
  await expect(
    page.getByRole("button", { name: "Đặt chỗ", exact: true }),
  ).toBeEnabled();
  stale = true;
  await page.clock.install();
  await page.clock.fastForward(21000);
  await expect(
    page.getByRole("button", { name: "Đặt chỗ", exact: true }),
  ).toBeDisabled();
  await expect(page.locator("#pk-free")).toHaveText("—/4");
});

test("personal history shows observed measurements and automatic closure", async ({
  page,
}) => {
  await setup(page);
  const row = {
    id: "11111111-2222-4222-8222-111111111111",
    slot_id: "A01",
    requested_at: "2026-12-16T12:00:00Z",
    ended_at: "2026-12-16T12:05:00Z",
    target_soc: 80,
    energy_kwh: 0.25,
    energy_valid: true,
    max_temp_c: 44,
    charging_started_at: "2026-12-16T12:01:00Z",
    charging_seconds: 12,
    measurement_complete: false,
    end_reason: "VEHICLE_DEPARTED",
  };
  await page.route("**/api/parking/bootstrap", (r) =>
    r.fulfill({ json: { slots: [], commands: [], sessions: [row] } }),
  );
  await login(page);
  await page
    .getByRole("link", { name: "Lịch sử", exact: true })
    .first()
    .click();
  await expect(page.locator("#uh-table-body")).toContainText("0.250 kWh");
  await expect(page.locator("#uh-table-body")).toContainText("44.0 °C");
  await expect(page.locator("#uh-table-body")).toContainText(
    "Tự đóng: xe đã rời ô",
  );
  await expect(page.locator("#uh-table-body")).toContainText("Có gián đoạn");
});
test("administrator Lich su shows whole-lot sessions with per-slot totals", async ({
  page,
}) => {
  await setup(page, "admin");
  const totals = { A01: 121, A02: 79, A03: 19, A04: 8 };
  await page.route("**/api/sessions**", (route) => {
    const url = new URL(route.request().url());
    const slot = url.searchParams.get("slotId");
    const row = {
      id: 1,
      slot_id: slot || "A01",
      started_at: "2026-12-21T03:41:11Z",
      ended_at: "2026-12-21T03:42:21Z",
      target_soc: 100,
      stop_reason: "FULL",
      measurement_source: "telemetry",
    };
    return route.fulfill({
      json: { data: [row], total: slot ? totals[slot] : 227, limit: 25, offset: 0 },
    });
  });
  await login(page);
  await expect(page.getByRole("link", { name: "Phiên sạc toàn bãi" })).toHaveCount(0);
  await page.getByRole("link", { name: "Lịch sử", exact: true }).first().click();
  await expect(page.getByRole("heading", { name: "Lịch sử sạc toàn bãi" })).toBeVisible();
  const box = page.locator("#slot-totals");
  await expect(box).toContainText("A01");
  await expect(box.locator("tr").nth(0)).toContainText("121");
  await expect(box.locator("tr").nth(1)).toContainText("79");
  await expect(box.locator("tr").nth(3)).toContainText("8");
  await expect(box).toContainText("Đã sạc đầy (đạt mốc)");
});
test("user Lich su only lists self-confirmed sessions and explains the rule", async ({
  page,
}) => {
  await setup(page);
  await login(page);
  await page.getByRole("link", { name: "Lịch sử", exact: true }).first().click();
  await expect(page.locator("#uh-empty-msg")).toContainText("tự xác nhận mình đang ở ô nào");
  await expect(page.locator("#uh-empty-msg")).toContainText("Lưu phiên sạc vào tài khoản");
  await expect(page.getByRole("heading", { name: "Lịch sử sạc toàn bãi" })).toHaveCount(0);
});
