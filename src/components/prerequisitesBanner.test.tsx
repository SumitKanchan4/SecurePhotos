/**
 * T57: when the external drive drops off, the banner says so and what to do, instead of
 * "AI Engine process exited prematurely (exit code: 0xc0000006)".
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import type { EngineProblemKind, SystemPrerequisites } from "../types";
import { PrerequisitesBanner, engineProblemTitle } from "./PrerequisitesBanner";
import { railStatus } from "./shell/IconRail";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn(async () => null) }));
vi.mock("../services/external", () => ({ openExternal: vi.fn() }));

const MESSAGES: Record<EngineProblemKind, string> = {
  drive_unplugged: "Plug it back in, straight into the computer rather than through a hub if you can, then click Recheck.",
  drive_dropped: "The photo engine stopped because the drive was unplugged for a moment. Restart SecurePhotos to carry on.",
  engine_stopped: "Click Start Engine to try again. If it stops again, View Logs shows what went wrong.",
  start_refused: "Couldn't create a secure access key for the engine.",
};

function stopped(kind: EngineProblemKind): SystemPrerequisites {
  return {
    python: { installed: true, version: "Embedded", executable: "securephotos-engine.exe", meets_minimum_version: true, minimum_required: "3.10" },
    backend: { running: false, port: 51234, url: "http://127.0.0.1:51234" },
    vcredist: { installed: true, download_url: "https://aka.ms/vs/17/release/vc_redist.x64.exe" },
    all_ready: false,
    error_message: MESSAGES[kind],
    error_kind: kind,
  };
}

function renderBanner(kind: EngineProblemKind) {
  const onStartEngine = vi.fn(async () => {});
  render(<PrerequisitesBanner prerequisites={stopped(kind)} isLoading={false} onRecheck={vi.fn(async () => true)} onStartEngine={onStartEngine} />);
  return { onStartEngine };
}

afterEach(() => vi.mocked(invoke).mockClear());

describe("the engine banner when the drive drops off (T57)", () => {
  it("says the drive isn't connected and offers only Recheck while it is gone", () => {
    renderBanner("drive_unplugged");
    expect(screen.getByText("The drive with your photos isn't connected.")).toBeTruthy();
    expect(screen.getByText(MESSAGES.drive_unplugged)).toBeTruthy();
    expect(screen.queryByText(/Engine Startup Warning/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Start Engine/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /View Logs/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Restart SecurePhotos/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Recheck/ })).toBeTruthy();
  });

  it("offers to restart the app once the drive is back", () => {
    const { onStartEngine } = renderBanner("drive_dropped");
    expect(screen.getByText("The drive with your photos was unplugged.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Start Engine/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Restart SecurePhotos/ }));
    expect(invoke).toHaveBeenCalledWith("relaunch_app");
    expect(onStartEngine).not.toHaveBeenCalled();
  });

  it("keeps Start Engine and the log for any other stop, in plain words", () => {
    const { onStartEngine } = renderBanner("engine_stopped");
    expect(screen.getByText("The photo engine stopped.")).toBeTruthy();
    expect(screen.queryByText(/prematurely|exit code/i)).toBeNull();
    expect(screen.getByRole("button", { name: /View Logs/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Restart SecurePhotos/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Start Engine/ }));
    expect(onStartEngine).toHaveBeenCalled();
  });

  it("names a refused start as one", () => {
    expect(engineProblemTitle("start_refused")).toBe("The photo engine couldn't start.");
    expect(engineProblemTitle(null)).toBe("The photo engine stopped.");
  });

  it("puts the drive in the rail's status line too", () => {
    expect(railStatus(true, false, true, "drive_unplugged")).toEqual({ tone: "problem", text: "Library drive not connected" });
    expect(railStatus(true, false, true, "drive_dropped")).toEqual({ tone: "problem", text: "Drive was unplugged: restart the app" });
    expect(railStatus(true, false, true, "engine_stopped").text).toBe("Engine offline: open Settings to fix");
  });
});
