import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// Mock the HTTP client so tests never hit a server (and never load axios).
jest.mock("./api", () => ({
  api: { get: jest.fn(), post: jest.fn(), put: jest.fn(), delete: jest.fn() },
  store: globalThis.sessionStorage,
  TOKEN_KEY: "sage_token",
  USER_KEY: "sage_user",
  API_BASE: "/api",
}));

/* eslint-disable import/first */
import { api } from "./api";
import App from "./App";
import { AuthProvider } from "./auth";
import ClearDataButton from "./components/ClearDataButton";
import CredentialsCard from "./components/CredentialsCard";
import RoleRoute from "./components/RoleRoute";
/* eslint-enable import/first */

const flags = (demo_mode, reset_data_allowed = false) =>
  api.get.mockImplementation((url) =>
    url === "/config/public"
      ? Promise.resolve({ data: { demo_mode, reset_data_allowed } })
      : Promise.resolve({ data: {} }));

const signIn = (user) => window.sessionStorage.setItem("sage_user", JSON.stringify(user));

beforeEach(() => {
  jest.clearAllMocks();
  window.sessionStorage.clear();
  window.history.pushState({}, "", "/");
});

describe("App shell", () => {
  test("signed-out visitor lands on the login form", async () => {
    flags(false);
    render(<App />);
    expect(await screen.findByRole("button", { name: /sign in/i })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/login");
  });

  test("real deployments never show the demo owner password", async () => {
    flags(false);
    render(<App />);
    await waitFor(() => expect(api.get).toHaveBeenCalledWith("/config/public"));
    expect(screen.queryByText("owner123")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /demo login details/i })).not.toBeInTheDocument();
  });

  test("public demo shows the demo logins", async () => {
    flags(true);
    render(<App />);
    expect(await screen.findByText("owner123")).toBeInTheDocument();
  });

  test("demo credentials stay hidden if the server can't be reached", async () => {
    api.get.mockRejectedValue(new Error("network"));
    render(<App />);
    await waitFor(() => expect(api.get).toHaveBeenCalled());
    expect(screen.queryByText("owner123")).not.toBeInTheDocument();
  });
});

describe("ClearDataButton", () => {
  test("renders only when the server allows the wipe", async () => {
    flags(false, true);
    render(<ClearDataButton label="Wipe it" />);
    expect(await screen.findByRole("button", { name: "Wipe it" })).toBeInTheDocument();
  });

  test.each([[true, false], [false, false]])(
    "hidden when demo_mode=%s and reset not allowed", async (demo, allowed) => {
      flags(demo, allowed);
      render(<ClearDataButton label="Wipe it" />);
      await waitFor(() => expect(api.get).toHaveBeenCalledWith("/config/public"));
      expect(screen.queryByRole("button", { name: "Wipe it" })).not.toBeInTheDocument();
    });
});

describe("CredentialsCard", () => {
  const owner = { id: 1, role: "owner", email: "owner@sage.school", name: "Owner" };

  test("hidden outside demo mode", async () => {
    flags(false);
    signIn(owner);
    render(<AuthProvider><CredentialsCard /></AuthProvider>);
    await waitFor(() => expect(api.get).toHaveBeenCalledWith("/config/public"));
    expect(screen.queryByText(/login credentials/i)).not.toBeInTheDocument();
  });

  test("shown on the public demo", async () => {
    flags(true);
    signIn(owner);
    render(<AuthProvider><CredentialsCard /></AuthProvider>);
    expect(await screen.findByText(/login credentials/i)).toBeInTheDocument();
  });
});

describe("RoleRoute", () => {
  const tree = (
    <AuthProvider>
      <MemoryRouter initialEntries={["/owner-only"]}>
        <Routes>
          <Route path="/" element={<div>home</div>} />
          <Route path="/login" element={<div>login page</div>} />
          <Route path="/owner-only"
                 element={<RoleRoute role="owner"><div>secret</div></RoleRoute>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );

  test("signed-out user is sent to login", () => {
    render(tree);
    expect(screen.getByText("login page")).toBeInTheDocument();
  });

  test("wrong role is sent home", () => {
    signIn({ id: 2, role: "student", email: "s@x.com" });
    render(tree);
    expect(screen.getByText("home")).toBeInTheDocument();
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  test("right role gets through", () => {
    signIn({ id: 1, role: "owner", email: "o@x.com" });
    render(tree);
    expect(screen.getByText("secret")).toBeInTheDocument();
  });
});
