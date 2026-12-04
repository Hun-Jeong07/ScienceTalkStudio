# 공유 가능한 합성 체험

서버 주소: **https://sciencetalk-studio.web.app/**

합성 과학 수업 발화 6개·모델 불일치 2개를 비교하고 화자/전사문/검토 완료를 수정합니다. **수정 저장**은 방문자의 브라우저 localStorage에만 저장하며 TXT·CSV·JSON도 브라우저에서 만듭니다. 원래 합성 예시와 수정 이력을 구분합니다. 안내음은 브라우저가 생성한 36초 구간 안내용 WAV이며 말소리나 실제 전사 음성이 아닙니다.

이 공개 체험은 실제 ASR·파일 업로드·로그인·Firestore/API·Kiwi와 연결하지 않습니다. 실제 MP3는 기존 PC 전용 앱의 `http://localhost:5180/`에서 사용자가 직접 처리합니다. 공개 체험의 변경 내용은 다른 방문자에게 공유되지 않습니다. 브라우저 데이터를 지우면 체험 저장본도 없어지므로 필요한 결과는 내보내세요.

Firebase **Hosting**에 정적 파일만 배포합니다. App Hosting/Functions/Cloud Run/결제 연결/요금제 변경은 수행하지 않습니다. VM의 기존 서비스·개인 시험 서버와 저장 자료는 공개하지 않으며, production API 기동 차단도 유지합니다. Hosting에서 기본 HTTPS 주소를 제공하므로 Termius/Nginx/DNS/방화벽 변경이 필요하지 않습니다. 무료 할당량의 적용을 받습니다.

## 재배포

프로젝트 폴더에서 다음 순서를 사용합니다. 서버용 `.env`와 녹음 폴더는 배포 대상이 아닙니다.

```powershell
Push-Location frontend
$env:VITE_PUBLIC_DEMO='true'
npm.cmd run build -- --outDir ../.local/public-demo-web
Remove-Item Env:VITE_PUBLIC_DEMO
Pop-Location
& .venv/Scripts/python.exe scripts/check-public-demo.py
& node_modules/.bin/firebase.cmd deploy --only hosting --config firebase.public-demo.json --project sciencetalk-studio
```

확인된 기존 Firebase 로그인 권한을 사용합니다. 일반 앱/PC 전용 빌드를 이 배포 폴더에 넣지 마세요. Firebase 저장 자료/Rules 배포 명령과 별개이며 이 설정에는 서버 프록시가 없습니다. 공개 체험에는 `connect-src 'none'` CSP를 적용해 화면 실행 후 외부 API 연결을 막습니다. 웹페이지/정적 파일 자체를 제공하는 Hosting의 일반 접속 처리는 발생합니다.
