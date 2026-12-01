/**
 * 로보그램 코딩캠프 수료증 발급 시스템 - 메인 애플리케이션
 * (학생 로그인, 발급 가능 기간 검증, 사진 업로드, 인쇄/다운로드 바인딩)
 */

const App = {
    currentStudent: null,
    currentInstitution: null,
    cameraStream: null,
    cameraFacingMode: 'user',
    pendingCapturedBase64: null,

    init: async () => {
        // 서버와 데이터 및 직인 실시간 동기화 초기화 (스마트폰 & PC 동일 데이터 보장)
        if (window.DB && window.DB.init) {
            await window.DB.init();
        }

        // 기관 목록 드롭다운 채우기
        await App.populateSchoolOptions();

        // 관리자 세션 체크
        if (window.AdminModule && window.AdminModule.checkAuth()) {
            const navBtn = document.getElementById('navAdminBtn');
            if (navBtn) navBtn.style.display = 'none';
            document.getElementById('navAdminLogoutBtn').style.display = 'inline-flex';
            document.getElementById('adminSection').style.display = 'block';
            document.getElementById('studentLoginCard').style.display = 'none';
            const secretFooter = document.getElementById('secretAdminFooter');
            if (secretFooter) secretFooter.style.display = 'none';
            await window.AdminModule.loadInstitutions();
            await window.AdminModule.loadStudents();
            return;
        }

        // 학생 세션 복원 (최신 기관 정보 및 과목/일정 실시간 반영)
        const cachedStudent = sessionStorage.getItem('current_student');
        if (cachedStudent) {
            App.currentStudent = JSON.parse(cachedStudent);
            const freshInst = await window.DB.getInstitutionByName(App.currentStudent.school_name);
            App.currentInstitution = freshInst || JSON.parse(sessionStorage.getItem('current_institution') || '{}');
            sessionStorage.setItem('current_institution', JSON.stringify(App.currentInstitution));
            App.showStudentDashboard();
        }
    },

    // ---------------- 학교 목록 드롭다운 ----------------
    populateSchoolOptions: async () => {
        const institutions = await window.DB.getInstitutions();
        const select = document.getElementById('studentSchoolSelect');
        if (select) {
            select.innerHTML = `<option value="">-- 학교 또는 교육기관을 선택하세요 --</option>` +
                institutions.map(inst => `<option value="${inst.name}">${inst.name}</option>`).join('');
        }
    },

    // ---------------- 학생 로그인 ----------------
    loginStudent: async (e) => {
        if (e) e.preventDefault();

        const schoolName = document.getElementById('studentSchoolSelect').value;
        const studentId = document.getElementById('studentIdInput').value.trim();
        const password = document.getElementById('studentPwInput').value.trim();

        if (!schoolName) {
            alert("소속 학교 또는 교육기관을 선택해주세요.");
            return;
        }
        if (!studentId || !password) {
            alert("아이디와 비밀번호를 모두 입력해주세요.");
            return;
        }

        const student = await window.DB.findStudent(schoolName, studentId, password);
        if (!student) {
            alert("일치하는 학생 정보가 없습니다.\n학교명, 아이디, 비밀번호를 다시 확인해주세요.");
            return;
        }

        const institution = await window.DB.getInstitutionByName(schoolName);
        if (!institution) {
            alert("해당 교육기관 정보를 찾을 수 없습니다.");
            return;
        }

        // 발급 기간 검증
        const validation = App.checkIssuePeriod(institution);
        if (!validation.canIssue) {
            alert(validation.message);
            // 기간 외라도 조회는 가능하게 할지, 안내 배너를 띄울지 결정
        }

        App.currentStudent = student;
        App.currentInstitution = institution;
        sessionStorage.setItem('current_student', JSON.stringify(student));
        sessionStorage.setItem('current_institution', JSON.stringify(institution));

        App.showStudentDashboard(validation);
    },

    // ---------------- 수료증 출력 가능 기간 체크 ----------------
    formatLocalDateTimeDisplay: (dateStr) => {
        if (!dateStr) return '';
        const d = new Date(dateStr);
        if (isNaN(d.getTime())) return '';
        const pad = (n) => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    },

    checkIssuePeriod: (institution) => {
        const now = new Date();
        const sDate = institution.issue_start_at ? new Date(institution.issue_start_at) : null;
        const eDate = institution.issue_end_at ? new Date(institution.issue_end_at) : null;

        const sStr = App.formatLocalDateTimeDisplay(institution.issue_start_at);
        const eStr = App.formatLocalDateTimeDisplay(institution.issue_end_at);

        if (sDate && now < sDate) {
            return {
                canIssue: false,
                type: 'waiting',
                message: `📢 현재 수료증 발급 준비 기간입니다.<br><span style="display:inline-block;margin-top:0.35rem;font-size:0.86rem;font-weight:600;">(발급 시작일시: ${sStr})</span>`
            };
        }
        if (eDate && now > eDate) {
            return {
                canIssue: false,
                type: 'expired',
                message: `⚠️ 수료증 출력 가능 기간이 마감되었습니다.<br><span style="display:inline-block;margin-top:0.35rem;font-size:0.86rem;font-weight:600;">(발급 종료일시: ${eStr})</span>`
            };
        }

        return {
            canIssue: true,
            type: 'active',
            message: `✅ 수료증 발급 가능 기간입니다.<br><span style="display:inline-block;margin-top:0.35rem;font-size:0.88rem;color:#047857;font-weight:600;">(~ ${eStr}까지)</span>`
        };
    },

    // ---------------- 학생 대시보드 화면 전환 ----------------
    showStudentDashboard: (validation = null) => {
        if (!validation) {
            validation = App.checkIssuePeriod(App.currentInstitution);
        }

        document.getElementById('studentLoginCard').style.display = 'none';
        document.getElementById('adminSection').style.display = 'none';
        const secretFooter = document.getElementById('secretAdminFooter');
        if (secretFooter) secretFooter.style.display = 'none';
        document.getElementById('studentDashboard').style.display = 'block';
        document.getElementById('navStudentLogoutBtn').style.display = 'inline-flex';

        // 학생 정보 텍스트 바인딩
        document.getElementById('dashStudentName').textContent = App.currentStudent.name;
        document.getElementById('dashSchoolName').textContent = App.currentInstitution.name;
        document.getElementById('dashCourseName').textContent = App.currentInstitution.course_name;

        // 발급 기간 안내 배너
        const alertBox = document.getElementById('issuePeriodAlert');
        if (alertBox) {
            if (!validation.canIssue) {
                alertBox.className = "alert-banner " + (validation.type === 'waiting' ? 'alert-warning' : 'alert-error');
                alertBox.innerHTML = `<strong>안내:</strong> ${validation.message}`;
                alertBox.style.display = 'flex';
                // 출력 버튼 비활성화
                document.getElementById('btnPrintA4').disabled = true;
                document.getElementById('btnDownloadPNG').disabled = true;
                document.getElementById('btnPrintA4').style.opacity = '0.5';
                document.getElementById('btnDownloadPNG').style.opacity = '0.5';
            } else {
                alertBox.className = "alert-banner alert-success";
                alertBox.innerHTML = `<span>${validation.message}</span>`;
                alertBox.style.display = 'flex';
                document.getElementById('btnPrintA4').disabled = false;
                document.getElementById('btnDownloadPNG').disabled = false;
                document.getElementById('btnPrintA4').style.opacity = '1';
                document.getElementById('btnDownloadPNG').style.opacity = '1';
            }
        }

        // 사진 썸네일 업데이트
        App.updatePhotoThumbnail();

        // 수료증 렌더링
        window.CertificateEngine.renderCertificate(App.currentStudent, App.currentInstitution);
    },

    updatePhotoThumbnail: () => {
        const thumb = document.getElementById('photoPreviewThumb');
        const emptySvg = document.getElementById('photoEmptySvg');
        const spinner = document.getElementById('photoUploadingSpinner');
        if (spinner) spinner.style.display = 'none';

        if (App.currentStudent && App.currentStudent.photo_url) {
            if (thumb) {
                thumb.src = App.currentStudent.photo_url;
                thumb.style.display = 'block';
            }
            if (emptySvg) emptySvg.style.display = 'none';
        } else {
            if (thumb) thumb.style.display = 'none';
            if (emptySvg) emptySvg.style.display = 'block';
        }
    },

    // ---------------- 세션 안전 복구 헬퍼 ----------------
    ensureCurrentContext: () => {
        if (!App.currentStudent) {
            try {
                const cached = sessionStorage.getItem('current_student');
                if (cached) App.currentStudent = JSON.parse(cached);
            } catch (e) {}
        }
        if (!App.currentInstitution) {
            try {
                const cachedInst = sessionStorage.getItem('current_institution');
                if (cachedInst) App.currentInstitution = JSON.parse(cachedInst);
            } catch (e) {}
        }
    },

    // ---------------- 압축된 사진을 수료증 UI에 최우선 반영 + 백그라운드 저장 ----------------
    applyStudentPhoto: async (compressedBase64) => {
        App.ensureCurrentContext();
        if (!App.currentStudent) {
            alert("로그인 정보가 만료되었습니다. 다시 로그인 후 사진을 등록해주세요.");
            App.updatePhotoThumbnail();
            return;
        }

        // 1. UI 및 수료증에 최우선 즉시 반영 (스토리지/네트워크 오류로 화면 반영이 막히지 않도록 분리)
        App.currentStudent.photo_url = compressedBase64;
        App.updatePhotoThumbnail();

        if (App.currentInstitution && window.CertificateEngine) {
            window.CertificateEngine.renderCertificate(App.currentStudent, App.currentInstitution);
        }

        const statusMsg = document.getElementById('photoStatusMsg');
        if (statusMsg) {
            statusMsg.textContent = "✅ 사진이 수료증에 정상 반영되었습니다!";
            statusMsg.style.color = "#059669";
            statusMsg.style.display = "block";
        }

        // 2. 세션 및 DB 저장은 개별 예외 처리로 안전하게 수행
        try {
            sessionStorage.setItem('current_student', JSON.stringify(App.currentStudent));
        } catch (storageErr) {
            console.warn("sessionStorage 저장 용량 제한:", storageErr);
        }

        try {
            if (window.DB && window.DB.updateStudentPhoto) {
                await window.DB.updateStudentPhoto(
                    App.currentStudent.school_name,
                    App.currentStudent.student_id,
                    compressedBase64
                );
            }
        } catch (dbErr) {
            console.warn("DB 사진 저장 중 오류(현재 화면 및 다운로드에는 정상 반영됨):", dbErr);
        }
    },

    // ---------------- 인앱 실시간 카메라 촬영 (모바일 탭 리로드 방지 + PC 웹캠 지원) ----------------
    openCameraCapture: async () => {
        const modal = document.getElementById('cameraCaptureModal');
        const fallbackInput = document.getElementById('cameraInput');

        // getUserMedia 미지원(HTTP 로컬 접속 등) 시 즉시 기본 카메라 앱으로 폴백
        if (!modal || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            if (fallbackInput) fallbackInput.click();
            return;
        }

        App.pendingCapturedBase64 = null;
        modal.style.display = 'flex';
        const started = await App.startCameraStream(App.cameraFacingMode);
        if (!started) {
            // 카메라 권한 거부 또는 장치 없음 시 모달을 닫고 기본 카메라/파일 선택으로 폴백
            App.closeCameraModal();
            if (fallbackInput) fallbackInput.click();
        }
    },

    startCameraStream: async (facingMode = 'user') => {
        App.stopCameraStream();

        const video = document.getElementById('cameraVideoPreview');
        const previewImg = document.getElementById('cameraCapturedPreview');
        const guide = document.getElementById('cameraGuideOverlay');
        const liveControls = document.getElementById('cameraLiveControls');
        const confirmControls = document.getElementById('cameraConfirmControls');

        if (previewImg) previewImg.style.display = 'none';
        if (video) video.style.display = 'block';
        if (guide) guide.style.display = 'flex';
        if (liveControls) liveControls.style.display = 'flex';
        if (confirmControls) confirmControls.style.display = 'none';

        try {
            let stream = null;
            try {
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { facingMode: { ideal: facingMode }, width: { ideal: 1280 }, height: { ideal: 960 } },
                    audio: false
                });
            } catch (constraintErr) {
                stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
            }

            App.cameraStream = stream;
            App.cameraFacingMode = facingMode;

            if (video) {
                video.srcObject = stream;
                video.style.transform = (facingMode === 'user') ? 'scaleX(-1)' : 'none';
                await video.play();
            }
            return true;
        } catch (err) {
            console.warn("실시간 카메라 실행 불가 (기본 카메라 입력으로 전환):", err);
            return false;
        }
    },

    switchCameraFacing: async () => {
        const nextMode = (App.cameraFacingMode === 'user') ? 'environment' : 'user';
        await App.startCameraStream(nextMode);
    },

    takeCameraSnapshot: () => {
        const video = document.getElementById('cameraVideoPreview');
        const previewImg = document.getElementById('cameraCapturedPreview');
        const guide = document.getElementById('cameraGuideOverlay');
        const liveControls = document.getElementById('cameraLiveControls');
        const confirmControls = document.getElementById('cameraConfirmControls');

        if (!video || !video.videoWidth || !video.videoHeight) {
            alert("카메라 화면이 준비될 때까지 잠시 기다려주세요.");
            return;
        }

        const targetW = 300;
        const targetH = 400;
        const canvas = document.createElement('canvas');
        canvas.width = targetW;
        canvas.height = targetH;
        const ctx = canvas.getContext('2d');

        const vw = video.videoWidth;
        const vh = video.videoHeight;
        const videoRatio = vw / vh;
        const targetRatio = targetW / targetH;
        let sx, sy, sw, sh;

        if (videoRatio > targetRatio) {
            sh = vh;
            sw = vh * targetRatio;
            sx = (vw - sw) / 2;
            sy = 0;
        } else {
            sw = vw;
            sh = vw / targetRatio;
            sx = 0;
            sy = (vh - sh) / 2;
        }

        ctx.save();
        if (App.cameraFacingMode === 'user') {
            ctx.translate(targetW, 0);
            ctx.scale(-1, 1);
        }
        ctx.drawImage(video, sx, sy, sw, sh, 0, 0, targetW, targetH);
        ctx.restore();

        App.pendingCapturedBase64 = canvas.toDataURL('image/jpeg', 0.88);

        if (previewImg) {
            previewImg.src = App.pendingCapturedBase64;
            previewImg.style.display = 'block';
        }
        video.style.display = 'none';
        if (guide) guide.style.display = 'none';
        if (liveControls) liveControls.style.display = 'none';
        if (confirmControls) confirmControls.style.display = 'grid';
    },

    retakeCameraPhoto: () => {
        App.pendingCapturedBase64 = null;
        const video = document.getElementById('cameraVideoPreview');
        const previewImg = document.getElementById('cameraCapturedPreview');
        const guide = document.getElementById('cameraGuideOverlay');
        const liveControls = document.getElementById('cameraLiveControls');
        const confirmControls = document.getElementById('cameraConfirmControls');

        if (previewImg) previewImg.style.display = 'none';
        if (video) video.style.display = 'block';
        if (guide) guide.style.display = 'flex';
        if (liveControls) liveControls.style.display = 'flex';
        if (confirmControls) confirmControls.style.display = 'none';
    },

    confirmCameraPhoto: async () => {
        const captured = App.pendingCapturedBase64;
        App.closeCameraModal();
        if (captured) {
            await App.applyStudentPhoto(captured);
        }
    },

    stopCameraStream: () => {
        if (App.cameraStream) {
            try {
                App.cameraStream.getTracks().forEach(track => track.stop());
            } catch (e) {}
            App.cameraStream = null;
        }
        const video = document.getElementById('cameraVideoPreview');
        if (video) {
            video.srcObject = null;
        }
    },

    closeCameraModal: () => {
        App.stopCameraStream();
        App.pendingCapturedBase64 = null;
        const modal = document.getElementById('cameraCaptureModal');
        if (modal) modal.style.display = 'none';
    },

    // ---------------- 이미지 소스 -> 3:4(300x400) JPEG 압축 헬퍼 ----------------
    cropSourceToBase64: (source, naturalW, naturalH) => {
        const targetW = 300;
        const targetH = 400;
        const canvas = document.createElement('canvas');
        canvas.width = targetW;
        canvas.height = targetH;
        const ctx = canvas.getContext('2d');

        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, targetW, targetH);

        const imgRatio = naturalW / naturalH;
        const targetRatio = targetW / targetH;
        let sx, sy, sw, sh;

        if (imgRatio > targetRatio) {
            sh = naturalH;
            sw = naturalH * targetRatio;
            sx = (naturalW - sw) / 2;
            sy = 0;
        } else {
            sw = naturalW;
            sh = naturalW / targetRatio;
            sx = 0;
            sy = (naturalH - sh) / 2;
        }

        ctx.drawImage(source, sx, sy, sw, sh, 0, 0, targetW, targetH);
        return canvas.toDataURL('image/jpeg', 0.88);
    },

    loadImageElement: (src) => {
        return new Promise((resolve, reject) => {
            const img = new Image();
            img.onload = () => resolve(img);
            img.onerror = (e) => reject(e);
            img.src = src;
        });
    },

    readFileAsDataURL: (file) => {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.onerror = (e) => reject(e);
            reader.readAsDataURL(file);
        });
    },

    // ---------------- 학생 사진 업로드 및 3단계 안전 EXIF/고화질 최적화 ----------------
    handlePhotoUpload: async (file, inputEl = null) => {
        if (!file) return;

        // 대용량 스마트폰 폰카 사진(최대 50MB) 완벽 지원
        if (file.size > 50 * 1024 * 1024) {
            alert("사진 용량은 최대 50MB 이하만 지원됩니다.");
            if (inputEl) inputEl.value = '';
            return;
        }

        const thumb = document.getElementById('photoPreviewThumb');
        const emptySvg = document.getElementById('photoEmptySvg');
        const spinner = document.getElementById('photoUploadingSpinner');
        const statusMsg = document.getElementById('photoStatusMsg');

        if (thumb) thumb.style.display = 'none';
        if (emptySvg) emptySvg.style.display = 'none';
        if (spinner) spinner.style.display = 'block';
        if (statusMsg) statusMsg.style.display = 'none';

        let compressedBase64 = null;

        try {
            // 1단계: createImageBitmap (EXIF 회전 자동 보정 + 고화질 폰카 메모리 절약)
            if (typeof createImageBitmap === 'function') {
                let bitmap = null;
                try {
                    try {
                        bitmap = await createImageBitmap(file, {
                            resizeWidth: 900,
                            resizeQuality: 'high',
                            imageOrientation: 'from-image'
                        });
                    } catch (optErr) {
                        bitmap = await createImageBitmap(file);
                    }
                    if (bitmap && bitmap.width > 0 && bitmap.height > 0) {
                        compressedBase64 = App.cropSourceToBase64(bitmap, bitmap.width, bitmap.height);
                    }
                } catch (bmpErr) {
                    console.warn("createImageBitmap 실패, FileReader로 전환:", bmpErr);
                } finally {
                    if (bitmap && typeof bitmap.close === 'function') {
                        try { bitmap.close(); } catch (e) {}
                    }
                }
            }

            // 2단계 Fallback: FileReader.readAsDataURL (모바일 카메라 임시 파일 핸들에 가장 안전)
            if (!compressedBase64) {
                try {
                    const dataUrl = await App.readFileAsDataURL(file);
                    const img = await App.loadImageElement(dataUrl);
                    const nw = img.naturalWidth || img.width;
                    const nh = img.naturalHeight || img.height;
                    if (nw > 0 && nh > 0) {
                        compressedBase64 = App.cropSourceToBase64(img, nw, nh);
                    }
                } catch (frErr) {
                    console.warn("FileReader 디코딩 실패, ObjectURL로 전환:", frErr);
                }
            }

            // 3단계 Fallback: URL.createObjectURL
            if (!compressedBase64) {
                const objectUrl = URL.createObjectURL(file);
                try {
                    const img = await App.loadImageElement(objectUrl);
                    const nw = img.naturalWidth || img.width;
                    const nh = img.naturalHeight || img.height;
                    if (nw > 0 && nh > 0) {
                        compressedBase64 = App.cropSourceToBase64(img, nw, nh);
                    }
                } finally {
                    URL.revokeObjectURL(objectUrl);
                }
            }

            if (!compressedBase64) {
                throw new Error("이미지 디코딩에 실패했습니다.");
            }

            await App.applyStudentPhoto(compressedBase64);
        } catch (err) {
            console.error("사진 처리 중 오류:", err);
            alert("사진을 불러오는 중 문제가 발생했습니다.\n'앨범에서 선택'으로 다시 시도하거나, Chrome/Safari 브라우저에서 실행해주세요.");
            App.updatePhotoThumbnail();
        } finally {
            // 반드시 파일 읽기가 모두 완료된 뒤에 input 값 리셋 (모바일 임시 파일 핸들 유실 방지)
            if (inputEl) {
                try { inputEl.value = ''; } catch (e) {}
            }
        }
    },

    // ---------------- 시크릿 관리자 모드 (3초 롱프레스) ----------------
    openAdminAuthModal: () => {
        const modal = document.getElementById('adminAuthModal');
        const input = document.getElementById('adminSecretPwInput');
        const err = document.getElementById('adminAuthError');
        if (!modal) return;
        if (err) err.style.display = 'none';
        if (input) input.value = '';
        modal.style.display = 'flex';
        setTimeout(() => {
            if (input) input.focus();
        }, 80);
    },

    closeAdminAuthModal: () => {
        const modal = document.getElementById('adminAuthModal');
        if (modal) modal.style.display = 'none';
    },

    submitAdminAuth: () => {
        const input = document.getElementById('adminSecretPwInput');
        const err = document.getElementById('adminAuthError');
        if (!input) return;
        const pw = input.value.trim();

        if (window.AdminModule && window.AdminModule.login(pw)) {
            App.closeAdminAuthModal();
            App.enterAdminMode();
        } else {
            if (err) err.style.display = 'block';
            input.select();
        }
    },

    enterAdminMode: () => {
        const navAdminBtn = document.getElementById('navAdminBtn');
        if (navAdminBtn) navAdminBtn.style.display = 'none';
        const navAdminLogoutBtn = document.getElementById('navAdminLogoutBtn');
        if (navAdminLogoutBtn) navAdminLogoutBtn.style.display = 'inline-flex';

        document.getElementById('studentLoginCard').style.display = 'none';
        const dash = document.getElementById('studentDashboard');
        if (dash) dash.style.display = 'none';
        const secretFooter = document.getElementById('secretAdminFooter');
        if (secretFooter) secretFooter.style.display = 'none';

        document.getElementById('adminSection').style.display = 'block';
        window.AdminModule.loadInstitutions();
        window.AdminModule.loadStudents();
    },

    initSecretAdminTrigger: () => {
        const banner = document.getElementById('secretAdminBanner');
        const progress = document.getElementById('secretHoldProgress');
        const hint = document.getElementById('secretHoldHint');
        if (!banner || !progress) return;

        let holdTimer = null;
        const HOLD_TIME_MS = 2500; // 2.5초 (관리자 체감상 가장 자연스럽고 신속함)

        const startHold = (e) => {
            if (e.type === 'mousedown' && e.button !== 0) return;

            banner.classList.add('holding');
            if (hint) hint.classList.add('active');

            progress.style.transition = `width ${HOLD_TIME_MS}ms cubic-bezier(0.1, 0.7, 0.1, 1)`;
            progress.style.width = '100%';

            holdTimer = setTimeout(() => {
                endHold();
                if (navigator.vibrate) {
                    try { navigator.vibrate(100); } catch(err){}
                }
                App.openAdminAuthModal();
            }, HOLD_TIME_MS);
        };

        const endHold = () => {
            if (holdTimer) {
                clearTimeout(holdTimer);
                holdTimer = null;
            }
            banner.classList.remove('holding');
            if (hint) hint.classList.remove('active');
            progress.style.transition = 'none';
            progress.style.width = '0%';
        };

        // PC 마우스 이벤트
        banner.addEventListener('mousedown', startHold);
        window.addEventListener('mouseup', endHold);
        banner.addEventListener('mouseleave', endHold);

        // 스마트폰 터치 이벤트
        banner.addEventListener('touchstart', startHold, { passive: true });
        window.addEventListener('touchend', endHold);
        window.addEventListener('touchcancel', endHold);

        // 컨텍스트 메뉴 팝업 방지
        banner.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            return false;
        });

        // PC 관리자 비밀 단축키 (Ctrl + Shift + A 또는 Alt + A)
        window.addEventListener('keydown', (e) => {
            if ((e.ctrlKey && e.shiftKey && (e.key === 'A' || e.key === 'a')) ||
                (e.altKey && (e.key === 'A' || e.key === 'a'))) {
                e.preventDefault();
                App.openAdminAuthModal();
            }
        });
    },

    // ---------------- 로그아웃 ----------------
    logoutStudent: () => {
        sessionStorage.removeItem('current_student');
        sessionStorage.removeItem('current_institution');
        App.currentStudent = null;
        App.currentInstitution = null;
        location.reload();
    }
};

// ---------------- DOM 초기화 ----------------
document.addEventListener('DOMContentLoaded', () => {
    App.init();
    App.initSecretAdminTrigger();

    // 학생 로그인 폼 제출
    const loginForm = document.getElementById('studentLoginForm');
    if (loginForm) {
        loginForm.addEventListener('submit', App.loginStudent);
    }

    // 학생 사진 파일 선택 및 카메라 촬영 이벤트 바인딩
    ['cameraInput', 'galleryInput', 'photoInput'].forEach(id => {
        const input = document.getElementById(id);
        if (input) {
            input.addEventListener('change', (e) => {
                const selectedFile = e.target.files && e.target.files[0];
                if (selectedFile) {
                    // input 리셋은 handlePhotoUpload 내부 finally에서 수행 (모바일 카메라 파일 핸들 유실 방지)
                    App.handlePhotoUpload(selectedFile, e.target);
                }
            });
        }
    });

    // A4 인쇄 버튼 클릭 (노트북/PC)
    const btnPrintA4 = document.getElementById('btnPrintA4');
    if (btnPrintA4) {
        btnPrintA4.addEventListener('click', () => {
            if (!App.currentStudent || !App.currentInstitution) return;
            window.CertificateEngine.printA4(App.currentStudent, App.currentInstitution);
        });
    }

    // PNG 고화질 다운로드 버튼 클릭 (스마트폰/PC)
    const btnDownloadPNG = document.getElementById('btnDownloadPNG');
    if (btnDownloadPNG) {
        btnDownloadPNG.addEventListener('click', () => {
            if (!App.currentStudent || !App.currentInstitution) return;
            window.CertificateEngine.downloadAsPNG(App.currentStudent, App.currentInstitution);
        });
    }

    // 관리자 버튼 (보이지 않더라도 핸들러 유지)
    const navAdminBtn = document.getElementById('navAdminBtn');
    if (navAdminBtn) {
        navAdminBtn.addEventListener('click', App.openAdminAuthModal);
    }

    // 관리자 로그아웃 버튼
    const navAdminLogoutBtn = document.getElementById('navAdminLogoutBtn');
    if (navAdminLogoutBtn) {
        navAdminLogoutBtn.addEventListener('click', window.AdminModule.logout);
    }

    // 학생 로그아웃 버튼
    const navStudentLogoutBtn = document.getElementById('navStudentLogoutBtn');
    if (navStudentLogoutBtn) {
        navStudentLogoutBtn.addEventListener('click', App.logoutStudent);
    }

    // 관리자 탭 전환
    document.querySelectorAll('.admin-tab-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            document.querySelectorAll('.admin-tab-btn').forEach(b => b.classList.remove('active'));
            e.target.classList.add('active');
            const target = e.target.dataset.tab;
            if (target === 'institutions') {
                document.getElementById('adminTabInstitutions').style.display = 'block';
                document.getElementById('adminTabStudents').style.display = 'none';
                window.AdminModule.loadInstitutions();
            } else {
                document.getElementById('adminTabInstitutions').style.display = 'none';
                document.getElementById('adminTabStudents').style.display = 'block';
                window.AdminModule.loadStudents();
            }
        });
    });

    // CSV 파일 업로드
    const csvFileInput = document.getElementById('csvFileInput');
    if (csvFileInput) {
        csvFileInput.addEventListener('change', (e) => {
            if (e.target.files && e.target.files[0]) {
                window.AdminModule.handleCSVUpload(e.target.files[0]);
            }
        });
    }

    // CSV 양식 다운로드
    const btnDownloadTemplate = document.getElementById('btnDownloadTemplate');
    if (btnDownloadTemplate) {
        btnDownloadTemplate.addEventListener('click', window.AdminModule.downloadTemplateCSV);
    }

    // 학생 필터 & 검색
    const schoolFilter = document.getElementById('adminStudentSchoolFilter');
    if (schoolFilter) {
        schoolFilter.addEventListener('change', window.AdminModule.loadStudents);
    }
    const searchInput = document.getElementById('adminStudentSearch');
    if (searchInput) {
        searchInput.addEventListener('input', window.AdminModule.loadStudents);
    }
});

window.App = App;
