import { describe, expect, it } from "vitest";
import { ApiError } from "../services/api";
import { classifyAuthFailure } from "../features/auth/AuthProvider";

describe("로그인 복구 안내", () => {
  it("401만 다시 로그인으로 안내한다", () => {
    expect(classifyAuthFailure(new ApiError("expired", 401))).toEqual({
      message: "로그인 시간이 만료되었습니다.",
      recovery: "login",
    });
  });

  it("서버와 네트워크 장애는 세션을 만료시키지 않고 재확인한다", () => {
    expect(classifyAuthFailure(new ApiError("unavailable", 503))).toEqual({
      message: "로그인 서버에 잠시 연결할 수 없습니다.",
      recovery: "retry",
    });
    expect(classifyAuthFailure(new TypeError("network"))).toEqual({
      message: "로그인 서버에 잠시 연결할 수 없습니다.",
      recovery: "retry",
    });
  });

  it("Firebase 팝업 오류는 이해하기 쉬운 문구로 바꾼다", () => {
    expect(
      classifyAuthFailure({ code: "auth/popup-blocked" }),
    ).toEqual({
      message: "팝업을 허용한 뒤 다시 시도하세요.",
      recovery: "login",
    });
  });
});
