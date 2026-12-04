import { readFile } from "node:fs/promises";
import { after, before, beforeEach, test } from "node:test";
import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
} from "@firebase/rules-unit-testing";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  query,
  setDoc,
  updateDoc,
  where,
} from "firebase/firestore";
const projectId = "demo-sciencetalk";
let env;
before(async () => {
  env = await initializeTestEnvironment({
    projectId,
    firestore: {
      host: "127.0.0.1",
      port: 8080,
      rules: await readFile(
        new URL("../firestore.rules", import.meta.url),
        "utf8",
      ),
    },
  });
});
beforeEach(async () => {
  await env.clearFirestore();
  await env.withSecurityRulesDisabled(async (context) => {
    const db = context.firestore();
    for (const uid of ["owner", "member", "other", "pending", "admin"])
      await setDoc(doc(db, "users", uid), {
        uid,
        role:
          uid === "pending"
            ? "pending"
            : uid === "admin"
              ? "admin"
              : "researcher",
        approved: uid !== "pending",
      });
    await setDoc(doc(db, "projects", "p1"), {
      owner_uid: "owner",
      collaborator_uids: ["member"],
      title: "합성 프로젝트",
    });
  });
});
after(async () => {
  await env?.cleanup();
});
test("운영 한도와 변경 이력은 관리자도 브라우저에서 직접 읽거나 변경할 수 없다", async () => {
  for (const uid of ["owner", "member", "admin", "pending"]) {
    const db = env.authenticatedContext(uid).firestore();
    for (const parts of [["operational_settings", "usage"], ["operational_settings", "usage", "events", "e1"]]) {
      await assertFails(getDoc(doc(db, ...parts)));
      await assertFails(setDoc(doc(db, ...parts), { revision: 1 }));
    }
  }
});
test("용어 목록과 불변 버전은 관리자도 브라우저에서 직접 읽거나 변경할 수 없다", async () => {
  for (const uid of ["owner", "member", "admin", "pending"]) {
    const db = env.authenticatedContext(uid).firestore();
    for (const parts of [["reference_catalogs", "science"], ["reference_catalogs", "science", "versions", "v1"]]) {
      await assertFails(getDoc(doc(db, ...parts)));
      await assertFails(setDoc(doc(db, ...parts), { revision: 1 }));
    }
  }
});
test("작업 메타데이터는 소유자도 브라우저에서 직접 읽거나 변경할 수 없다", async () => {
  await env.withSecurityRulesDisabled(async (context) => {
    await setDoc(doc(context.firestore(), "projects", "p1", "jobs", "job1"), {
      status: "READY",
      owner_uid: "owner",
    });
  });
  for (const uid of ["owner", "member", "admin"]) {
    const ref = doc(
      env.authenticatedContext(uid).firestore(),
      "projects",
      "p1",
      "jobs",
      "job1",
    );
    await assertFails(getDoc(ref));
    await assertFails(setDoc(ref, { status: "READY", owner_uid: uid }));
  }
});
test("전사 실행과 결과 참조는 브라우저 직접 접근을 거부한다", async () => {
  const parts = ["projects", "p1", "jobs", "job1", "runs", "run1"];
  await env.withSecurityRulesDisabled(async (context) => {
    await setDoc(doc(context.firestore(), ...parts), {
      status: "SUCCEEDED",
      mode: "mock",
    });
  });
  for (const uid of ["owner", "member", "admin"]) {
    const ref = doc(env.authenticatedContext(uid).firestore(), ...parts);
    await assertFails(getDoc(ref));
    await assertFails(setDoc(ref, { status: "SUCCEEDED", mode: "live" }));
  }
});
test("수정본과 감사 이력도 브라우저 직접 읽기와 쓰기를 거부한다", async () => {
  for (const kind of ["segments", "edits", "review_metadata"]) {
    const parts = ["projects", "p1", "jobs", "job1", "runs", "run1", kind, "entry1"];
    await env.withSecurityRulesDisabled(async (context) => {
      await setDoc(doc(context.firestore(), ...parts), {text: "합성 발화", revision: 2});
    });
    for (const uid of ["owner", "member", "admin"]) {
      const ref = doc(env.authenticatedContext(uid).firestore(), ...parts);
      await assertFails(getDoc(ref));
      await assertFails(setDoc(ref, {text: "changed", revision: 3}));
    }
  }
});
test("비로그인과 승인 대기는 프로젝트를 읽을 수 없다", async () => {
  await assertFails(
    getDoc(doc(env.unauthenticatedContext().firestore(), "projects", "p1")),
  );
  await assertFails(
    getDoc(
      doc(env.authenticatedContext("pending").firestore(), "projects", "p1"),
    ),
  );
});
test("소유자와 공유받은 사용자만 읽을 수 있다", async () => {
  await assertSucceeds(
    getDoc(
      doc(env.authenticatedContext("owner").firestore(), "projects", "p1"),
    ),
  );
  await assertSucceeds(
    getDoc(
      doc(env.authenticatedContext("member").firestore(), "projects", "p1"),
    ),
  );
  await assertFails(
    getDoc(
      doc(env.authenticatedContext("other").firestore(), "projects", "p1"),
    ),
  );
  await assertFails(
    getDoc(
      doc(env.authenticatedContext("admin").firestore(), "projects", "p1"),
    ),
  );
});
test("사용자는 자신을 승인하거나 역할을 올릴 수 없다", async () => {
  const db = env
    .authenticatedContext("pending", { admin: true, role: "admin" })
    .firestore();
  await assertFails(
    updateDoc(doc(db, "users", "pending"), { approved: true, role: "admin" }),
  );
  await assertFails(getDoc(doc(db, "projects", "p1")));
  await assertFails(
    setDoc(doc(db, "users", "fake"), { role: "admin", approved: true }),
  );
});
test("프로필은 자기 정보만 읽는다", async () => {
  const db = env.authenticatedContext("owner").firestore();
  await assertSucceeds(getDoc(doc(db, "users", "owner")));
  await assertFails(getDoc(doc(db, "users", "member")));
  await assertFails(getDocs(collection(db, "users")));
});
test("프로젝트 직접 생성과 수정은 소유자라도 금지한다", async () => {
  const db = env.authenticatedContext("owner").firestore();
  await assertFails(setDoc(doc(db, "projects", "new"), { owner_uid: "owner" }));
  await assertFails(
    updateDoc(doc(db, "projects", "p1"), { owner_uid: "other" }),
  );
});
test("프로젝트 전체 조회는 막고 자기 프로젝트 쿼리만 허용한다", async () => {
  const db = env.authenticatedContext("owner").firestore();
  await assertFails(getDocs(collection(db, "projects")));
  await assertSucceeds(
    getDocs(
      query(collection(db, "projects"), where("owner_uid", "==", "owner")),
    ),
  );
});
test("초대 해제와 승인 철회는 기존 세션에도 즉시 적용된다", async () => {
  const db = env.authenticatedContext("member").firestore();
  await assertSucceeds(getDoc(doc(db, "projects", "p1")));
  await env.withSecurityRulesDisabled((context) =>
    updateDoc(doc(context.firestore(), "projects", "p1"), {
      collaborator_uids: [],
    }),
  );
  await assertFails(getDoc(doc(db, "projects", "p1")));
  await env.withSecurityRulesDisabled((context) =>
    updateDoc(doc(context.firestore(), "users", "owner"), {
      approved: false,
      role: "pending",
    }),
  );
  await assertFails(
    getDoc(
      doc(env.authenticatedContext("owner").firestore(), "projects", "p1"),
    ),
  );
});

test("보존 정책·보호·삭제 요청과 이력은 브라우저에서 직접 접근하지 못한다",async()=>{
  const paths=[["operational_settings","retention"],["operational_settings","retention","events","e1"],
    ["projects","p1","jobs","job1","retention","control"],["projects","p1","jobs","job1","deletion_requests","r1"],
    ["projects","p1","jobs","job1","deletion_requests","r1","events","e1"]];
  for(const uid of ["owner","member","admin","pending"]){
    const db=env.authenticatedContext(uid).firestore();
    for(const parts of paths){await assertFails(getDoc(doc(db,...parts)));await assertFails(setDoc(doc(db,...parts),{status:"APPROVED"}))}
  }
});

test('보존본 메타데이터는 소유자와 관리자도 브라우저 SDK로 직접 읽거나 위조하지 못한다',async()=>{
  for(const uid of ['owner','member','admin','pending']) {
    const db=env.authenticatedContext(uid).firestore();
    const path=['projects','p1','jobs','job1','runs','run1','snapshots','snapshot1'];
    await assertFails(getDoc(doc(db,...path)));
    await assertFails(setDoc(doc(db,...path),{state:'READY',owner_uid:uid}));
    await assertFails(getDocs(collection(db,...path.slice(0,-1))));
  }
});

test('통합 검증 보고서는 브라우저 SDK의 직접 접근과 위조를 차단한다',async()=>{
  for(const uid of ['owner','member','admin','pending']) {
    const db=env.authenticatedContext(uid).firestore();
    const path=['projects','p1','jobs','job1','runs','run1','validation_reports','report1'];
    await assertFails(getDoc(doc(db,...path)));
    await assertFails(setDoc(doc(db,...path),{read_only:true,owner_uid:uid}));
    await assertFails(getDocs(collection(db,...path.slice(0,-1))));
  }
});

test('연구 평가 보고서는 브라우저 SDK에서 직접 조회하거나 위조하지 못한다',async()=>{
  for(const uid of ['owner','member','admin','pending']) {
    const db=env.authenticatedContext(uid).firestore();
    const path=['projects','p1','jobs','job1','runs','run1','evaluation_reports','report1'];
    await assertFails(getDoc(doc(db,...path,'evidence','validation')));
    await assertFails(setDoc(doc(db,...path,'evidence','validation'),{copy_sha256:'forged'}));
    await assertFails(getDoc(doc(db,...path)));
    await assertFails(setDoc(doc(db,...path),{read_only:true,owner_uid:uid}));
    await assertFails(getDocs(collection(db,...path.slice(0,-1))));
  }
});

test('연구 시간 기록과 자기 활성 포인터도 브라우저 SDK의 직접 접근을 막는다',async()=>{
  for(const uid of ['owner','member','admin','pending']){
    const db=env.authenticatedContext(uid).firestore();
    for(const parts of [['projects','p1','jobs','job1','runs','run1','study_sessions','s1'],
      ['projects','p1','jobs','job1','runs','run1','study_sessions','s1','events','e1'],['users',uid,'study_state','active']]){
      await assertFails(getDoc(doc(db,...parts)));await assertFails(setDoc(doc(db,...parts),{active_ms:1}));
    }
  }
});
