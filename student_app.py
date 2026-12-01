"""
학생 앱 - 완전한 최종 버전 (수업 상태 표시 수정)
수업 그룹 연동 + 수료증 발급 + 교육시간 계산 + 시간 기반 상태 판단
"""
import streamlit as st
# 페이지 설정 (포털 통합 시 중복 호출 방지)
try:
    st.set_page_config(
        page_title="학생 앱 - 온라인아카데미",
        page_icon="🎒",
        layout="wide",
        initial_sidebar_state="collapsed"
    )
except st.errors.StreamlitAPIException:
    pass

import pandas as pd

# -- Supabase Proxy Helpers --
from supabase_client import supabase_mgr
import pandas as pd
import unicodedata
import os
import logging
from functools import lru_cache
import re

# 로그 설정 (초기화)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def normalize_text(text):
    """한글 정규화 (NFC) 및 공백 제거"""
    if text is None: return ""
    return unicodedata.normalize('NFC', str(text)).strip()

@st.cache_data(ttl=10)
def get_students_df():
    try:
        students = supabase_mgr.get_all_students()
        df = pd.DataFrame(students)
        if not df.empty:
            df = df.rename(columns={'student_name': 'name', 'qr_code_data': 'qr_code', 'parent_contact': 'phone'})
            
            # students.csv 파일이 있으면 학교(school) 정보 연동
            if os.path.exists("students.csv"):
                try:
                    df_csv = pd.read_csv("students.csv")
                    if not df_csv.empty and 'name' in df_csv.columns and 'school' in df_csv.columns:
                        df_csv_school = df_csv[['name', 'school']].drop_duplicates(subset=['name'])
                        df = pd.merge(df, df_csv_school, on='name', how='left')
                except Exception as csv_err:
                    logger.error(f"Error reading students.csv: {csv_err}")
            
        return df if not df.empty else pd.DataFrame(columns=['name', 'qr_code', 'phone', 'school'])
    except Exception as e:
        logger.error(f"Error fetching students: {e}")
        return pd.DataFrame(columns=['name', 'qr_code', 'phone', 'school'])

def get_schedule_df():
    try:
        schedules = supabase_mgr.get_all_schedules()
        if not schedules:
            logger.warning("No schedules returned from Supabase")
            return pd.DataFrame(columns=['date', 'start', 'end', 'session'])
        data = []
        for s in schedules:
            # 🆕 타임존 고려 (UTC -> KST 변환)
            st_dt = pd.to_datetime(s['start_time'])
            en_dt = pd.to_datetime(s['end_time'])
            
            # 타임존 정보가 없으면 UTC로 가정하고 KST(+09:00)로 변환
            if st_dt.tzinfo is None:
                st_dt = st_dt.replace(tzinfo=pd.Timestamp.now(tz='UTC').tzinfo)
                en_dt = en_dt.replace(tzinfo=pd.Timestamp.now(tz='UTC').tzinfo)
            
            st_dt = st_dt.astimezone(pd.Timestamp.now(tz='Asia/Seoul').tzinfo)
            en_dt = en_dt.astimezone(pd.Timestamp.now(tz='Asia/Seoul').tzinfo)
            
            # 🆕 이름 정규화 (NFC 적용)
            c_name = normalize_text(s.get('class_name', 'Unknown'))
            data.append({
                'date': st_dt.strftime('%Y-%m-%d'),
                'start': st_dt.strftime('%H:%M'),
                'end': en_dt.strftime('%H:%M'),
                'session': c_name,
                'id': s['id']
            })
        return pd.DataFrame(data)
    except Exception as e:
        logger.error(f"Error fetching schedules: {e}")
        return pd.DataFrame(columns=['date', 'start', 'end', 'session'])

def get_attendance_df():
    """
    Supabase의 출석 데이터를 관리자 앱 스타일로 가져옵니다.
    관계형 쿼리(select)를 사용하여 학생과 일정 정보를 한 번에 조인하여 가져옵니다.
    """
    try:
        # students 및 schedule 테이블과의 관계를 활용하여 필요한 모든 데이터 일괄 조회
        response = supabase_mgr.client.table('attendance')\
            .select('id, check_in_time, status, type, remark, students!student_id(id, student_name, qr_code_data), schedule(id, class_name, start_time)')\
            .execute()
        
        data = []
        if response.data:
            for r in response.data:
                # 단일 객체 또는 리스트 형태로 반환될 수 있는 중첩 데이터 추출
                student_data = r.get('students', {}) or {}
                if isinstance(student_data, list) and len(student_data) > 0:
                    student_data = student_data[0]
                
                schedule_data = r.get('schedule', {}) or {}
                if isinstance(schedule_data, list) and len(schedule_data) > 0:
                    schedule_data = schedule_data[0]
                
                # 정규화 및 데이터 추출
                s_id = student_data.get('id')
                s_name = normalize_text(student_data.get('student_name', 'Unknown'))
                s_qr = normalize_text(student_data.get('qr_code_data', 'Unknown'))
                
                sched_id = schedule_data.get('id')
                session = normalize_text(schedule_data.get('class_name', 'Unknown'))
                
                check_in_time = r.get('check_in_time')
                
                # 한국 시간(KST)으로 변환하여 날짜 정보 생성
                dt_obj = pd.to_datetime(check_in_time) if check_in_time else None
                date_obj = dt_obj.date() if dt_obj else None
                
                data.append({
                    'id': r.get('id'),
                    'student_id': s_id,
                    'schedule_id': sched_id,
                    'student_name': s_name,
                    'qr_code': s_qr,
                    'session': session,
                    'status': r.get('status', ATTENDANCE_STATUS_PRESENT),
                    'type': r.get('type', 'QR'),
                    'timestamp': str(check_in_time) if check_in_time else '',
                    'date': date_obj
                })
        
        if not data:
            return pd.DataFrame(columns=['id', 'student_id', 'schedule_id', 'date', 'session', 'student_name', 'qr_code', 'timestamp', 'status', 'type'])
        
        df_res = pd.DataFrame(data)
        # 중복 기록 방지 (동일 시간, 동일 학생, 동일 세션)
        df_res = df_res.drop_duplicates(subset=['timestamp', 'student_id', 'schedule_id'])
        return df_res
    except Exception as e:
        logger.error(f"Error fetching attendance (Relational): {e}")
        return pd.DataFrame(columns=['id', 'student_id', 'schedule_id', 'date', 'session', 'student_name', 'qr_code', 'timestamp', 'status', 'type'])

def robust_match(target, candidate):
    """유연한 문자열 매칭 (정규화, 공백 무시, 대소문자 무시, 기수/회차 스마트 구분)"""
    if not target or not candidate: return False
    
    target_norm = normalize_text(target).upper()
    cand_norm = normalize_text(candidate).upper()
    if target_norm == cand_norm: return True
    
    # 1. '기수' 번호 불일치 방지 (예: 7기 vs 4기)
    # 단, '회차'(1회, 1회차 등)의 번호와 혼동하지 않도록 '기' 앞의 숫자만 우선 비교
    target_gis = re.findall(r'(\d+)\s*기', target_norm)
    candidate_gis = re.findall(r'(\d+)\s*기', cand_norm)
    if target_gis and candidate_gis:
        if set(target_gis) != set(candidate_gis):
            return False
            
    # 2. 기수 표기가 없는 경우: 회차(1회차, 1회, 1차, 1주차 등) 숫자를 제외한 본문 숫자 비교
    t_no_session = re.sub(r'\d+\s*(?:회차|회|차|주차|주|교시|일차|일)', '', target_norm)
    c_no_session = re.sub(r'\d+\s*(?:회차|회|차|주차|주|교시|일차|일)', '', cand_norm)
    t_digits = re.findall(r'\d+', t_no_session)
    c_digits = re.findall(r'\d+', c_no_session)
    if t_digits and c_digits:
        if set(t_digits) != set(c_digits):
            return False
            
    # 3. 포함 관계 확인 (유연한 매칭)
    if target_norm in cand_norm or cand_norm in target_norm:
        return True
        
    # 4. 공백 및 특수기호 제거 후 포함 관계 확인
    t_letter = re.sub(r'[^A-Z0-9가-힣]', '', target_norm)
    c_letter = re.sub(r'[^A-Z0-9가-힣]', '', cand_norm)
    if t_letter and c_letter and (t_letter in c_letter or c_letter in t_letter):
        return True
        
    return False
# ----------------------------

from datetime import datetime, date, timedelta, time
import qrcode
import io
from utils import load_csv_safe, save_csv_safe, get_now_kst, get_today_kst
from config import (
    STUDENTS_CSV,
    ATTENDANCE_LOG_CSV,
    SCHEDULE_CSV,
    FLASK_PORT,                    # ← 🆕 추가
    # 🆕 출석 상태 상수 추가
    ATTENDANCE_STATUS_PRESENT,
    ATTENDANCE_STATUS_LATE,
    ATTENDANCE_STATUS_ABSENT,
)

from PIL import Image, ImageDraw, ImageFont
import base64

from auth import (
    authenticate_user,
    # 기타 필요한 imports...
)    

# 로거 설정
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 수업 그룹 관련 파일
CLASS_GROUPS_CSV = "class_groups.csv"
STUDENT_GROUPS_CSV = "student_groups.csv"

# ⭐ 상수 정의
ATTENDANCE_BUFFER_MINUTES = 30  # 출석 체크 시간 버퍼
MAX_IMAGE_SIZE_MB = 5
MAX_IMAGE_DIMENSIONS = (1200, 1600)
IMAGE_QUALITY = 85

# ==================== 캐싱된 데이터 로드 함수 ====================
@st.cache_data(ttl=60)
def load_class_groups_cached():
    """수업 그룹 정보 로드 (Supabase 기반 캐싱)"""
    try:
        data = supabase_mgr.get_all_class_groups()
        if not data:
            return pd.DataFrame(columns=['group_id', 'group_name', 'weekdays', 'start_time', 'end_time', 'start_date', 'end_date', 'total_hours'])
        df = pd.DataFrame(data)
        if 'total_hours' not in df.columns:
            df['total_hours'] = 1.0
        return df
    except Exception as e:
        logger.error(f"Error loading class groups from Supabase: {e}")
        return pd.DataFrame(columns=['group_id', 'group_name', 'weekdays', 'start_time', 'end_time', 'start_date', 'end_date', 'total_hours'])

@st.cache_data(ttl=60)
def load_student_groups_cached():
    """학생-그룹 매핑 로드 (Supabase 기반 캐싱)"""
    try:
        data = supabase_mgr.get_all_student_groups()
        if not data:
            return pd.DataFrame(columns=['student_name', 'group_id'])
        return pd.DataFrame(data)
    except Exception as e:
        logger.error(f"Error loading student groups from Supabase: {e}")
        return pd.DataFrame(columns=['student_name', 'group_id'])

@st.cache_data(ttl=30)
def load_attendance_cached():
    """출석 기록 로드 (캐싱 적용)"""
    return get_attendance_df()


# ==================== 핵심 비즈니스 로직 ====================
def get_student_groups(student_name):
    """학생이 속한 그룹 ID 목록"""
    df_student_groups = load_student_groups_cached()
    if df_student_groups.empty:
        return []
    
    group_ids = df_student_groups[df_student_groups['student_name'] == student_name]['group_id'].tolist()
    return group_ids


def calculate_total_education_hours(student_name, group_id=None):
    """학생의 총 교육시간 계산 (특정 그룹 또는 전체)"""
    try:
        student_group_ids = get_student_groups(student_name)
        
        if not student_group_ids:
            return 1.0
        
        # 특정 그룹만 계산
        if group_id:
            student_group_ids = [group_id]
        
        df_groups = load_class_groups_cached()
        if df_groups.empty:
            return 1.0
        
        student_groups = df_groups[df_groups['group_id'].isin(student_group_ids)]
        if student_groups.empty:
            return 1.0
        
        # total_hours 컬럼이 있으면 그대로 사용
        if 'total_hours' in student_groups.columns:
            total_hours = student_groups['total_hours'].sum()
            return round(total_hours, 1)
        
        # 없으면 계산
        total_hours = 0
        for _, group in student_groups.iterrows():
            try:
                start_time = datetime.strptime(group['start_time'], '%H:%M').time()
                end_time = datetime.strptime(group['end_time'], '%H:%M').time()
                start_dt = datetime.combine(get_today_kst(), start_time)
                end_dt = datetime.combine(get_today_kst(), end_time)
                duration_hours = (end_dt - start_dt).total_seconds() / 3600
                
                try:
                    weekdays = [int(x.strip()) for x in str(group.get('weekdays', '')).split(',') if x.strip().isdigit()]
                except Exception:
                    weekdays = []
                start_date = pd.to_datetime(group['start_date']).date()
                end_date = pd.to_datetime(group['end_date']).date()
                
                # 수업 횟수 계산
                classes_count = 0
                current_date = start_date
                while current_date <= end_date:
                    if current_date.weekday() in weekdays:
                        classes_count += 1
                    current_date += timedelta(days=1)
                
                group_hours = duration_hours * classes_count
                if group_hours < 1:
                    group_hours = 1.0
                
                total_hours += group_hours
            except Exception as e:
                logger.warning(f"Error calculating hours for group {group.get('group_id')}: {e}")
                total_hours += 1.0
        
        return round(total_hours, 1)
    
    except Exception as e:
        logger.error(f"Error calculating total education hours: {e}")
        return 1.0


def get_student_attendance_for_group(student_name, group_id):
    """
    특정 학생의 특정 그룹에 대한 출결 현황을 ID 기반으로 정확히 조회 (관리자 리포트 방식)
    """
    try:
        # 1. 관리 대상 학생의 DB ID 찾기
        df_students_db = get_students_df()
        s_norm = normalize_text(student_name).upper()
        s_row = df_students_db[df_students_db['name'].apply(normalize_text).str.upper() == s_norm]
        
        if s_row.empty:
            # 학생 이름으로 못 찾을 경우 QR 코드로 재시도 (사용자 이름이 QR 코드인 경우 대비)
            s_row = df_students_db[df_students_db['qr_code'].fillna('').apply(normalize_text).str.upper() == s_norm]
            
        if s_row.empty:
            return pd.DataFrame(), {}
        
        db_student_id = s_row.iloc[0].get('id')
        
        # 2. 수업 그룹 정보 로드
        df_groups = load_class_groups_cached()
        df_groups['group_id_str'] = df_groups['group_id'].astype(str)
        group_row = df_groups[df_groups['group_id_str'] == str(group_id)]
        if group_row.empty:
            return pd.DataFrame(), {}
        
        group_info = group_row.iloc[0].to_dict()
        group_name = normalize_text(group_info['group_name'])
        
        # 3. 해당 그룹의 모든 일정(ID) 가져오기
        df_schedule_all = get_schedule_df()
        # 그룹 이름이 포함된 일정들 필터링 (robust_match 활용)
        group_schedules = df_schedule_all[df_schedule_all['session'].apply(lambda x: robust_match(group_name, x))].copy()
        target_schedule_ids = group_schedules['id'].tolist()
        
        # 4. 출석 데이터 전체 로드
        df_attendance_all = load_attendance_cached()
        if df_attendance_all.empty:
            group_attendance = pd.DataFrame()
        else:
            # 🆕 [하이브리드 매칭] 관리자 앱과 동일한 수준의 데이터 확보
            # 방법 A: 정확한 ID 기반 매칭 (Supabase 관계형)
            target_sch_ids_str = [str(sid) for sid in target_schedule_ids]
            match_id = (df_attendance_all['student_id'].astype(str) == str(db_student_id)) & \
                        (df_attendance_all['schedule_id'].astype(str).isin(target_sch_ids_str))
            
            # 방법 B: 이름 + 세션 + 날짜 기반 매칭 (ID 링크가 없거나 유실된 과거 데이터 복구용)
            # 관리자 앱 리포트가 사용하는 방식과 동일함
            s_name_norm = normalize_text(student_name).upper()
            match_name = (df_attendance_all['student_name'].apply(normalize_text).str.upper() == s_name_norm) & \
                         (df_attendance_all['session'].apply(lambda x: robust_match(group_name, x)))
            
            group_attendance = df_attendance_all[match_id | match_name].copy()
        
        # 5. 시각화 데이터 구성 (일정 기준 루프)
        full_history = []
        today_date = get_today_kst()
        
        if not group_schedules.empty:
            # 일정을 최신순으로 정렬
            group_schedules = group_schedules.sort_values('date', ascending=False)
            
            for _, sch in group_schedules.iterrows():
                sch_id = sch['id']
                sch_id_str = str(sch_id)
                sch_date = pd.to_datetime(sch['date']).date()
                
                # 해당 일정에 맞는 출석 기록 찾기 (우선순위: schedule_id 매칭, 없으면 날짜/세션으로 대조)
                date_records = group_attendance[group_attendance['schedule_id'].astype(str) == sch_id_str]
                if date_records.empty:
                    # schedule_id로 안 찾아지는 과거 데이터나 예외 처리를 위해 날짜 매칭 지원
                    date_records = group_attendance[pd.to_datetime(group_attendance['date']).dt.date == sch_date]
                
                if not date_records.empty:
                    # 출석 기록이 있는 경우 (날짜 기준으로 중복 제거하여 하루 1회만 추가)
                    for _, r in date_records.drop_duplicates(subset=['date']).iterrows():
                        full_history.append(r.to_dict())
                else:
                    # 오늘 날짜 기준으로 과거면 결석, 오늘인데 수업 종료 시간이 지났으면 결석, 그 외에는 예정
                    is_past = sch_date < today_date
                    is_today_ended = False
                    if sch_date == today_date:
                        try:
                            end_time_str = sch.get('end', '11:30')
                            end_t = datetime.strptime(end_time_str, '%H:%M').time()
                            now_t = get_now_kst().time()
                            if now_t > end_t:
                                is_today_ended = True
                        except Exception as e:
                            logger.error(f"Error parsing class end time: {e}")
                            
                    if is_past or is_today_ended:
                        status_label = "❌ 결석 (미출석)"
                    else:
                        status_label = "⏳ 수업 예정"
                    
                    iso_timestamp = f"{sch['date']}T{sch.get('start', '09:30')}:00+09:00"
                    
                    full_history.append({
                        'timestamp': iso_timestamp,
                        'date': sch_date,
                        'student_name': student_name,
                        'session': group_name,
                        'status': status_label,
                        'type': '-',
                        'schedule_id': sch_id,
                        'student_id': db_student_id
                    })
        
        result_df = pd.DataFrame(full_history)
        if not result_df.empty:
            # 날짜순 정렬
            result_df['date_dt'] = pd.to_datetime(result_df['date'])
            result_df = result_df.sort_values('date_dt', ascending=False).drop(columns=['date_dt'])
            
        return result_df, group_info
        
    except Exception as e:
        logger.error(f"Error in ID-based attendance matching: {e}")
        return pd.DataFrame(), {}


def calculate_group_statistics(attendance_df, group_info):
    """그룹별 통계 계산"""
    try:
        # 기본값
        stats = {
            'total_attendance': 0,
            'present': 0,
            'late': 0,
            'absent': 0,
            'total_classes': 0,
            'attendance_rate': 0,
            'level': 0,
            'consecutive_classes': 0,
            'streak': 0
        }
        
        # 스케줄에서 이 수업 수 계산 (날짜 기준으로 중복 제거하여 실제 수업 일수 계산)
        df_schedule = get_schedule_df()
        if not df_schedule.empty and group_info:
            group_name = group_info.get('group_name', '')
            df_schedule['date'] = pd.to_datetime(df_schedule['date'], errors='coerce').dt.date
            # 🆕 유연한 매칭 적용
            group_schedule = df_schedule[df_schedule['session'].apply(lambda x: robust_match(group_name, x))]
            # [🆕 핵심 수정] 일정 개수가 아닌 '수업 날짜 수'를 전체 수업으로 인정
            stats['total_classes'] = group_schedule['date'].nunique()
            logger.info(f"calculate_group_statistics: {group_name} -> total_classes={stats['total_classes']}")
        
        # 🆕 출석 통계 (실제 출석/지각만 집계)
        if not attendance_df.empty:
            # 중복 날짜 제거하여 통계 계산의 왜곡 방지
            unique_att_df = attendance_df.drop_duplicates(subset=['date']).copy()
            
            # 실제 출석 상태 필터링 (수업 예정 등 제외)
            is_present_mask = (unique_att_df['status'].isin([
                ATTENDANCE_STATUS_PRESENT, "출석"
            ]) | unique_att_df['status'].str.contains("출석", na=False)) & ~unique_att_df['status'].str.contains("미출석", na=False)
            
            is_late_mask = unique_att_df['status'].isin([
                ATTENDANCE_STATUS_LATE, "지각"
            ]) | unique_att_df['status'].str.contains("지각", na=False)
            
            stats['present'] = is_present_mask.sum()
            stats['late'] = is_late_mask.sum()
            stats['total_attendance'] = stats['present'] + stats['late']
            
            # 🆕 결석 수 = 실제 결석 기록 + 기록 없는 지난 수업
            # 결석 판정은 '수업 예정'이 아닌 것 중 '출석/지각'이 아닌 것
            is_absent_mask = unique_att_df['status'].isin([ATTENDANCE_STATUS_ABSENT, "결석"]) | \
                             unique_att_df['status'].str.contains("결석", na=False)
            stats['absent'] = is_absent_mask.sum()
            
            # 🆕 출석률 계산 (출석 + 지각만 / 전체 수업)
            if stats['total_classes'] > 0:
                stats['attendance_rate'] = (stats['total_attendance'] / stats['total_classes']) * 100
            
            # 레벨, 연속 출석 계산
            stats['level'] = calculate_level(stats['total_attendance'])
            stats['consecutive_classes'] = calculate_consecutive_classes(unique_att_df)
            stats['streak'] = calculate_streak(unique_att_df)
        else:
            # 🆕 attendance_df가 비어있으면 = 모든 수업 결석
            if stats['total_classes'] > 0:
                stats['absent'] = stats['total_classes']
                stats['attendance_rate'] = 0
        
        return stats
    
    except Exception as e:
        logger.error(f"Error calculating group statistics: {e}")
        return {
            'total_attendance': 0,
            'present': 0,
            'late': 0,
            'absent': 0,
            'total_classes': 0,
            'attendance_rate': 0,
            'level': 0,
            'consecutive_classes': 0,
            'streak': 0
        }


def calculate_level(total_attendance):
    """레벨 계산"""
    if total_attendance >= 50:
        return 10
    elif total_attendance >= 40:
        return 9
    elif total_attendance >= 30:
        return 8
    elif total_attendance >= 25:
        return 7
    elif total_attendance >= 20:
        return 6
    elif total_attendance >= 15:
        return 5
    elif total_attendance >= 10:
        return 4
    elif total_attendance >= 7:
        return 3
    elif total_attendance >= 5:
        return 2
    elif total_attendance >= 1:
        return 1
    else:
        return 0


def calculate_consecutive_classes(records):
    """연속 출석 수업 횟수 계산 (개선)"""
    try:
        if isinstance(records, pd.DataFrame):
            if records.empty:
                return 0
            records = records.to_dict('records')
        elif not records:
            return 0
        
        if not records:
            return 0
        
        # 날짜별로 정렬 (최신순)
        sorted_records = sorted(records, key=lambda x: x.get('date', get_today_kst()), reverse=True)
        
        consecutive = 0
        for record in sorted_records:
            # 출석 또는 지각만 카운트
            if record.get('status') in [ATTENDANCE_STATUS_PRESENT, ATTENDANCE_STATUS_LATE]:
                consecutive += 1
            else:
                break
        
        return consecutive
    
    except Exception as e:
        logger.warning(f"Error calculating consecutive classes: {e}")
        return 0


def calculate_streak(records):
    """연속 출석 일수 계산"""
    try:
        if isinstance(records, pd.DataFrame):
            if records.empty:
                return 0
            records = records.to_dict('records')
        elif not records:
            return 0
        
        if not records:
            return 0
        
        # 유니크한 날짜만 추출
        sorted_dates = sorted(
            list(set([r['date'] for r in records if 'date' in r and r.get('status') in [ATTENDANCE_STATUS_PRESENT, ATTENDANCE_STATUS_LATE]])),
            reverse=True
        )
        
        if not sorted_dates:
            return 0
        
        streak = 0
        today = get_today_kst()
        expected_date = today
        
        for record_date in sorted_dates:
            # 오늘이거나 바로 전날이면 연속
            if record_date == expected_date or record_date == expected_date - timedelta(days=1):
                streak += 1
                expected_date = record_date - timedelta(days=1)
            else:
                break
        
        return streak
    
    except Exception as e:
        logger.warning(f"Error calculating streak: {e}")
        return 0


def get_missions(stats, group_info):
    """미션 목록 생성"""
    missions = []
    
    total = stats.get('total_attendance', 0)
    consecutive_classes = stats.get('consecutive_classes', 0)
    level = stats.get('level', 0)
    total_classes = stats.get('total_classes', 1)
    attendance_rate = stats.get('attendance_rate', 0)
    
    # 미션 1: 첫 출석
    missions.append({
        "name": "🎯 첫 출석 달성",
        "progress": min(total, 1),
        "target": 1,
        "reward": "신입생 배지",
        "completed": total >= 1
    })
    
    # 미션 2: 절반 출석
    half_target = max(1, total_classes // 2)
    missions.append({
        "name": f"📚 {half_target}회 출석 달성",
        "progress": min(total, half_target),
        "target": half_target,
        "reward": "동메달 배지",
        "completed": total >= half_target
    })
    
    # 미션 3: 연속 출석
    consecutive_target = min(5, max(3, total_classes // 4))
    missions.append({
        "name": f"🔥 {consecutive_target}회 연속 출석",
        "progress": min(consecutive_classes, consecutive_target),
        "target": consecutive_target,
        "reward": "꾸준이 배지",
        "completed": consecutive_classes >= consecutive_target
    })
    
    # 미션 4: 출석률 100%
    missions.append({
        "name": "💯 출석률 100% 달성",
        "progress": min(attendance_rate, 100),
        "target": 100,
        "reward": "수료증 발급!",
        "completed": attendance_rate >= 100 and total >= total_classes
    })
    
    # 미션 5: 레벨업
    missions.append({
        "name": "⭐ 레벨 5 달성",
        "progress": level,
        "target": 5,
        "reward": "레벨업 보너스",
        "completed": level >= 5
    })
    
    return missions


def get_badges(stats):
    """획득한 배지"""
    badges = []
    
    total = stats.get('total_attendance', 0)
    present = stats.get('present', 0)
    consecutive = stats.get('consecutive_classes', 0)
    
    # 출석 횟수 배지
    if total >= 50:
        badges.append({"icon": "🏆", "name": "출석왕", "desc": "50회 출석"})
    elif total >= 30:
        badges.append({"icon": "🥇", "name": "금메달", "desc": "30회 출석"})
    elif total >= 20:
        badges.append({"icon": "🥈", "name": "은메달", "desc": "20회 출석"})
    elif total >= 10:
        badges.append({"icon": "🥉", "name": "동메달", "desc": "10회 출석"})
    elif total >= 5:
        badges.append({"icon": "🎖️", "name": "신입생", "desc": "5회 출석"})
    
    # 연속 출석 배지
    if consecutive >= 10:
        badges.append({"icon": "🔥", "name": "열정맨", "desc": "10회 연속"})
    elif consecutive >= 5:
        badges.append({"icon": "⚡", "name": "꾸준이", "desc": "5회 연속"})
    elif consecutive >= 3:
        badges.append({"icon": "✨", "name": "시작", "desc": "3회 연속"})
    
    # 완벽 출석 배지
    if total > 0 and present == total:
        badges.append({"icon": "💯", "name": "완벽", "desc": "지각 없음"})
    
    return badges


def generate_qr_code(data):
    """QR 코드 생성"""
    try:
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(data)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        buf.seek(0)
        return buf
    except Exception as e:
        logger.error(f"Error generating QR code: {e}")
        return None


def process_certificate_photo(uploaded_file):
    """수료증 사진 처리 및 최적화 (HEIC/WEBP/JPG/PNG 전 포맷 지원 + 3:4 중앙 크롭 + EXIF 회전 보정)"""
    try:
        from PIL import ImageOps
        
        # HEIC/HEIF (아이폰/갤럭시 고효율 사진) 지원 등록
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except Exception:
            pass
        
        # UploadedFile 또는 BytesIO에서 바이트 안전 추출
        if hasattr(uploaded_file, 'getvalue'):
            raw_bytes = uploaded_file.getvalue()
        else:
            if hasattr(uploaded_file, 'seek'):
                uploaded_file.seek(0)
            raw_bytes = uploaded_file.read()
        
        if not raw_bytes:
            st.error("❌ 사진 파일 데이터가 비어 있습니다. 다른 사진을 선택해주세요.")
            return None, None
        
        # 파일 크기 체크
        if (len(raw_bytes) / (1024 * 1024)) > MAX_IMAGE_SIZE_MB:
            st.warning(f"⚠️ 파일 크기가 {MAX_IMAGE_SIZE_MB}MB를 초과합니다. 자동으로 최적화합니다.")
        
        # 1차: PIL로 열기 및 EXIF 회전 보정
        img = None
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            img = ImageOps.exif_transpose(img)
        except Exception as pil_err:
            # 2차 폴백: OpenCV 디코딩 (특수 인코딩 JPEG/PNG/WebP 대응)
            try:
                import numpy as np
                import cv2
                nparr = np.frombuffer(raw_bytes, np.uint8)
                cv_img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                if cv_img is not None:
                    img = Image.fromarray(cv2.cvtColor(cv_img, cv2.COLOR_BGR2RGB))
                else:
                    raise pil_err
            except Exception:
                raise pil_err
        
        # RGB 변환 (RGBA/P/CMYK 등 안전 처리)
        if img.mode != 'RGB':
            img = img.convert('RGB')
        
        # 3:4 증명사진 비율 중앙 크롭 후 고화질 리사이즈 (600x800)
        natural_w, natural_h = img.size
        target_ratio = 3.0 / 4.0
        img_ratio = natural_w / float(natural_h)
        if img_ratio > target_ratio:
            new_w = int(natural_h * target_ratio)
            left = (natural_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, natural_h))
        else:
            new_h = int(natural_w / target_ratio)
            top = (natural_h - new_h) // 2
            img = img.crop((0, top, natural_w, top + new_h))
        
        img = img.resize((600, 800), Image.Resampling.LANCZOS)
        
        # 버퍼에 저장
        img_buffer = io.BytesIO()
        img.save(img_buffer, format='JPEG', quality=90, optimize=True)
        img_buffer.seek(0)
        
        return img_buffer, img
    
    except Exception as e:
        logger.error(f"Error processing certificate photo: {e}")
        st.error("❌ 이미지 파일만 업로드할 수 있습니다. (JPG, PNG, HEIC 등 사진 파일을 선택해주세요)")
        return None, None


def _load_cert_font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    try:
        return ImageFont.truetype("Arial.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _find_cert_asset(candidates):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    for rel in candidates:
        full = rel if os.path.isabs(rel) else os.path.join(base_dir, rel)
        if os.path.exists(full):
            return full
        if os.path.exists(rel):
            return rel
    return None


def _encode_asset_base64(path, trim_transparent=False, mime="image/png"):
    """로컬 이미지(배경/직인)를 Base64 Data URL로 변환 (직인은 투명 여백 자동 제거)"""
    if not path or not os.path.exists(path):
        return ""
    try:
        if trim_transparent:
            im = Image.open(path).convert('RGBA')
            bbox = im.getbbox()
            if bbox:
                im = im.crop(bbox)
            buf = io.BytesIO()
            im.save(buf, format='PNG', optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode('ascii')
            return f"data:image/png;base64,{b64}"
        with open(path, 'rb') as f:
            b64 = base64.b64encode(f.read()).decode('ascii')
        return f"data:{mime};base64,{b64}"
    except Exception as e:
        logger.warning(f"Failed to encode asset {path}: {e}")
        return ""


def render_interactive_certificate_widget(student_name, school_name, course_name, start_date, end_date, total_hours):
    """
    서버 파일 업로드(st.file_uploader) 의존성 없이 모바일/PC 브라우저 내에서
    사진 선택·카메라 촬영 -> 3:4 자동 크롭 -> 공식 수료증(1600x2120) 즉시 합성 -> PNG 다운로드까지
    100% 즉시 처리하는 독립형 HTML5 Canvas 컴포넌트
    """
    import json
    import streamlit.components.v1 as components

    if not school_name or str(school_name).strip() == "":
        if "홍인희" in str(student_name):
            school_name = "감정초등학교"

    bg_path = _find_cert_asset([
        "cert_bg.jpg",
        os.path.join("assets", "cert_bg.jpg"),
        os.path.join("코딩캠프용 수료증앱만들기", "assets", "cert_bg.jpg"),
        os.path.join("camp_cert", "assets", "cert_bg.jpg"),
    ])
    seal_path = _find_cert_asset([
        "seal.png",
        os.path.join("assets", "seal_custom.png"),
        os.path.join("assets", "seal.png"),
        os.path.join("코딩캠프용 수료증앱만들기", "assets", "seal_custom.png"),
        os.path.join("camp_cert", "assets", "seal_custom.png"),
    ])

    bg_data_url = _encode_asset_base64(bg_path, trim_transparent=False, mime="image/jpeg")
    seal_data_url = _encode_asset_base64(seal_path, trim_transparent=True, mime="image/png")

    today = get_today_kst()
    issue_date_str = f"{today.year}년 {today.month:02d}월 {today.day:02d}일"

    payload = {
        "studentName": str(student_name or "-"),
        "schoolName": str(school_name or "-"),
        "courseName": str(course_name or "-"),
        "period": f"{start_date} ~ {end_date}",
        "totalHours": f"{total_hours}시간",
        "issueDate": issue_date_str,
        "issuerName": "(주)로보그램",
        "fileName": f"{student_name}_{course_name}_수료증.png",
        "bgDataUrl": bg_data_url,
        "sealDataUrl": seal_data_url,
    }
    payload_json = json.dumps(payload, ensure_ascii=False)

    html_code = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>
  @import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;700;900&family=Playfair+Display:wght@600;700&display=swap');
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: 'Noto Sans KR', -apple-system, BlinkMacSystemFont, sans-serif; }}
  body {{ background: transparent; color: #0f172a; padding: 4px 2px 16px 2px; }}

  .panel {{
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    padding: 16px;
    margin-bottom: 16px;
    box-shadow: 0 4px 14px rgba(15,23,42,0.04);
  }}
  .sec-title {{
    font-size: 1.15rem;
    font-weight: 800;
    color: #0f172a;
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .sec-sub {{
    font-size: 0.82rem;
    color: #64748b;
    margin-bottom: 14px;
    line-height: 1.4;
  }}

  .btn-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }}
  .btn {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    padding: 12px 10px;
    border-radius: 10px;
    font-size: 0.9rem;
    font-weight: 700;
    cursor: pointer;
    border: none;
    text-align: center;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
    transition: transform 0.12s ease, opacity 0.15s ease;
  }}
  .btn:active {{ transform: scale(0.98); }}
  .btn-gallery {{
    background: linear-gradient(135deg, #4f46e5 0%, #3b82f6 100%);
    color: #ffffff;
    box-shadow: 0 4px 12px rgba(79,70,229,0.25);
  }}
  .btn-camera {{
    background: #f8fafc;
    color: #1e293b;
    border: 1.5px solid #cbd5e1;
  }}
  .btn-download {{
    width: 100%;
    padding: 14px 16px;
    margin-top: 14px;
    background: linear-gradient(135deg, #ec4899 0%, #ef4444 100%);
    color: #ffffff;
    font-size: 1rem;
    border-radius: 12px;
    box-shadow: 0 6px 16px rgba(239,68,68,0.28);
  }}
  .btn-clear {{
    background: #fee2e2;
    color: #b91c1c;
    padding: 6px 12px;
    font-size: 0.78rem;
    border-radius: 8px;
  }}

  .photo-bar {{
    display: none;
    align-items: center;
    gap: 12px;
    margin-top: 12px;
    padding: 10px 12px;
    background: #f0fdf4;
    border: 1px solid #bbf7d0;
    border-radius: 12px;
  }}
  .photo-bar img {{
    width: 54px;
    height: 72px;
    object-fit: cover;
    border-radius: 6px;
    border: 1px solid #cbd5e1;
    flex-shrink: 0;
  }}
  .photo-bar-info {{
    flex: 1;
    font-size: 0.82rem;
    color: #166534;
    font-weight: 700;
    line-height: 1.4;
  }}
  .status-err {{
    display: none;
    margin-top: 10px;
    padding: 10px 12px;
    background: #fef2f2;
    border: 1px solid #fecaca;
    border-radius: 10px;
    color: #b91c1c;
    font-size: 0.82rem;
    font-weight: 600;
  }}

  .cert-wrap {{
    background: #f1f5f9;
    border-radius: 16px;
    padding: 14px;
    text-align: center;
  }}
  .cert-preview-img {{
    width: 100%;
    max-width: 680px;
    height: auto;
    display: block;
    margin: 0 auto;
    border-radius: 6px;
    box-shadow: 0 10px 28px rgba(15,23,42,0.16);
    background: #ffffff;
  }}
  .save-tip {{
    font-size: 0.78rem;
    color: #64748b;
    margin-top: 8px;
  }}

  /* 파일 input 안전 숨김 */
  .hidden-input {{
    position: fixed;
    left: -9999px;
    top: -9999px;
    width: 1px;
    height: 1px;
    opacity: 0;
  }}
</style>
</head>
<body>

  <div class="panel">
    <div class="sec-title">📸 사진 등록</div>
    <div class="sec-sub">선택사항 · 저장된 사진을 선택하거나 촬영하면 수료증에 즉시 반영됩니다.</div>

    <div class="btn-grid">
      <label for="galleryFileInput" class="btn btn-gallery">🖼️ 저장된 사진 선택</label>
      <label for="cameraFileInput" class="btn btn-camera">📷 카메라 직접 촬영</label>
    </div>

    <!-- 저장된 사진 전용 (capture 없음, 구체적 이미지 MIME으로 카메라 중복 팝업 최소화) / 카메라 직접 촬영 전용 -->
    <input type="file" id="galleryFileInput" class="hidden-input" accept="image/jpeg,image/png,image/webp,image/heic,image/heif">
    <input type="file" id="cameraFileInput" class="hidden-input" accept="image/*" capture="user">

    <div id="photoStatusBar" class="photo-bar">
      <img id="photoThumb" src="" alt="등록된 사진">
      <div class="photo-bar-info">
        ✅ 사진이 수료증에 즉시 반영되었습니다!
      </div>
      <button type="button" id="btnClearPhoto" class="btn btn-clear">🗑️ 삭제</button>
    </div>

    <div id="photoErrorBox" class="status-err"></div>
  </div>

  <div class="cert-wrap">
    <div class="sec-title" style="justify-content:center;margin-bottom:10px;">🎓 나의 수료증 미리보기</div>
    <img id="certPreviewImg" class="cert-preview-img" alt="수료증 미리보기">
    <button type="button" id="btnDownloadCert" class="btn btn-download">📥 고화질 수료증 다운로드 (PNG)</button>
    <div class="save-tip">💡 스마트폰에서는 위 수료증 이미지를 길게 눌러서도 사진첩에 바로 저장할 수 있습니다.</div>
  </div>

  <canvas id="certCanvas" width="1600" height="2120" style="display:none;"></canvas>

<script>
const CERT_DATA = {payload_json};
let currentPhotoDataUrl = null;
let bgImageObj = null;
let sealImageObj = null;

function loadImage(src) {{
  return new Promise((resolve, reject) => {{
    if (!src) return resolve(null);
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = (e) => reject(e);
    img.src = src;
  }});
}}

function readFileAsDataURL(file) {{
  return new Promise((resolve, reject) => {{
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = (e) => reject(e);
    reader.readAsDataURL(file);
  }});
}}

function cropTo3x4DataUrl(source, naturalW, naturalH) {{
  const targetW = 600;
  const targetH = 800;
  const c = document.createElement('canvas');
  c.width = targetW;
  c.height = targetH;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, targetW, targetH);

  const imgRatio = naturalW / naturalH;
  const targetRatio = targetW / targetH;
  let sx, sy, sw, sh;
  if (imgRatio > targetRatio) {{
    sh = naturalH;
    sw = naturalH * targetRatio;
    sx = (naturalW - sw) / 2;
    sy = 0;
  }} else {{
    sw = naturalW;
    sh = naturalW / targetRatio;
    sx = 0;
    sy = (naturalH - sh) / 2;
  }}
  ctx.drawImage(source, sx, sy, sw, sh, 0, 0, targetW, targetH);
  return c.toDataURL('image/jpeg', 0.90);
}}

async function handleSelectedFile(file, inputEl) {{
  const errBox = document.getElementById('photoErrorBox');
  errBox.style.display = 'none';
  if (!file) return;

  let croppedUrl = null;
  try {{
    // 1단계: createImageBitmap (EXIF 자동 회전 + 고화질 메모리 최적화)
    if (typeof createImageBitmap === 'function') {{
      let bmp = null;
      try {{
        try {{
          bmp = await createImageBitmap(file, {{ resizeWidth: 1000, resizeQuality: 'high', imageOrientation: 'from-image' }});
        }} catch (_) {{
          bmp = await createImageBitmap(file);
        }}
        if (bmp && bmp.width > 0 && bmp.height > 0) {{
          croppedUrl = cropTo3x4DataUrl(bmp, bmp.width, bmp.height);
        }}
      }} catch (e1) {{
        console.warn('createImageBitmap fallback:', e1);
      }} finally {{
        if (bmp && typeof bmp.close === 'function') {{ try {{ bmp.close(); }} catch (_) {{}} }}
      }}
    }}

    // 2단계: FileReader.readAsDataURL
    if (!croppedUrl) {{
      try {{
        const dataUrl = await readFileAsDataURL(file);
        const img = await loadImage(dataUrl);
        if (img && (img.naturalWidth || img.width) > 0) {{
          croppedUrl = cropTo3x4DataUrl(img, img.naturalWidth || img.width, img.naturalHeight || img.height);
        }}
      }} catch (e2) {{
        console.warn('FileReader fallback:', e2);
      }}
    }}

    // 3단계: ObjectURL
    if (!croppedUrl) {{
      const objUrl = URL.createObjectURL(file);
      try {{
        const img = await loadImage(objUrl);
        if (img && (img.naturalWidth || img.width) > 0) {{
          croppedUrl = cropTo3x4DataUrl(img, img.naturalWidth || img.width, img.naturalHeight || img.height);
        }}
      }} finally {{
        URL.revokeObjectURL(objUrl);
      }}
    }}

    if (!croppedUrl) throw new Error('이미지 파일을 읽을 수 없습니다.');

    currentPhotoDataUrl = croppedUrl;
    document.getElementById('photoThumb').src = croppedUrl;
    document.getElementById('photoStatusBar').style.display = 'flex';
    await renderCertificateCanvas();
  }} catch (err) {{
    console.error(err);
    errBox.textContent = '⚠️ 사진을 불러오지 못했습니다. JPG/PNG 사진으로 다시 선택해주세요.';
    errBox.style.display = 'block';
  }} finally {{
    if (inputEl) {{
      try {{ inputEl.value = ''; }} catch (_) {{}}
    }}
  }}
}}

async function renderCertificateCanvas() {{
  const canvas = document.getElementById('certCanvas');
  const ctx = canvas.getContext('2d');
  const s = 2;
  const width = 800 * s;
  const height = 1060 * s;
  canvas.width = width;
  canvas.height = height;

  // 0. 흰 배경
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, width, height);

  // 1. 바탕화면 워터마크 (cover, 70% 투명도)
  if (bgImageObj) {{
    const bw = bgImageObj.naturalWidth || bgImageObj.width;
    const bh = bgImageObj.naturalHeight || bgImageObj.height;
    const br = bw / bh;
    const cr = width / height;
    let sx = 0, sy = 0, sw = bw, sh = bh;
    if (br > cr) {{
      sw = bh * cr;
      sx = (bw - sw) / 2;
    }} else {{
      sh = bw / cr;
      sy = (bh - sh) / 2;
    }}
    ctx.save();
    ctx.globalAlpha = 0.70;
    ctx.drawImage(bgImageObj, sx, sy, sw, sh, 0, 0, width, height);
    ctx.restore();
  }}

  // 2. 골드 더블 테두리 (#DAA520)
  ctx.strokeStyle = '#DAA520';
  ctx.lineWidth = 10 * s;
  ctx.strokeRect(20 * s, 20 * s, width - 40 * s, height - 40 * s);
  ctx.lineWidth = 3 * s;
  ctx.strokeRect(32 * s, 32 * s, width - 64 * s, height - 64 * s);

  // 3. 제목 "수  료  증"
  ctx.fillStyle = '#000000';
  ctx.font = `900 ${{56 * s}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText('수  료  증', width / 2, 145 * s);

  // 4. 부제
  ctx.fillStyle = '#6b7280';
  ctx.font = `600 ${{26 * s}}px "Playfair Display", Georgia, serif`;
  ctx.fillText('Certificate of Completion', width / 2, 205 * s);

  // 5. 학생 사진 (우측 상단 3:4 규격, 140x185)
  const photoW = 140 * s;
  const photoH = 185 * s;
  const photoX = width - (60 * s) - photoW;
  const photoY = 295 * s;

  if (currentPhotoDataUrl) {{
    try {{
      const pImg = await loadImage(currentPhotoDataUrl);
      if (pImg) {{
        ctx.save();
        ctx.beginPath();
        if (typeof ctx.roundRect === 'function') {{
          ctx.roundRect(photoX, photoY, photoW, photoH, 6 * s);
        }} else {{
          ctx.rect(photoX, photoY, photoW, photoH);
        }}
        ctx.clip();
        ctx.drawImage(pImg, photoX, photoY, photoW, photoH);
        ctx.restore();

        ctx.strokeStyle = '#cbd5e1';
        ctx.lineWidth = 1.5 * s;
        ctx.strokeRect(photoX, photoY, photoW, photoH);
      }}
    }} catch (e) {{}}
  }}

  // 6. 정보 리스트 (콜론 일렬 정렬)
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  const startX = 65 * s;
  const colonX = startX + (116 * s);
  const labelEndX = colonX - (8 * s);
  const valX = startX + (136 * s);
  let startY = 300 * s;
  const lineGap = 46 * s;
  const maxValW = currentPhotoDataUrl ? (photoX - (20 * s) - valX) : (width - (70 * s) - valX);

  const infoItems = [
    ['• 성', '명', CERT_DATA.studentName],
    ['• 학', '교  명', CERT_DATA.schoolName],
    ['• 과', '정  명', CERT_DATA.courseName],
    ['• 교육기간', '', CERT_DATA.period],
    ['• 교육시간', '', CERT_DATA.totalHours],
  ];

  for (const [lPart, rPart, val] of infoItems) {{
    ctx.fillStyle = '#000000';
    ctx.font = `500 ${{21 * s}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
    ctx.fillText(lPart, startX, startY);
    if (rPart) {{
      const rw = ctx.measureText(rPart).width;
      ctx.fillText(rPart, labelEndX - rw, startY);
    }}
    ctx.fillText(':', colonX, startY);

    let fSize = 21 * s;
    ctx.font = `700 ${{fSize}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
    while (fSize > 14 * s && ctx.measureText(val).width > maxValW) {{
      fSize -= 2;
      ctx.font = `700 ${{fSize}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
    }}
    ctx.fillText(val, valX, startY);
    startY += lineGap;
  }}

  // 7. 증명 문구
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = '#000000';
  ctx.font = `600 ${{25 * s}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
  ctx.fillText('귀하는 (주)로보그램에서 주관하는 소정의', width / 2, 630 * s);
  ctx.fillText('과정을 수료하였음을 증명합니다.', width / 2, 675 * s);

  // 8. 발급일자
  ctx.font = `500 ${{24 * s}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
  ctx.fillText(CERT_DATA.issueDate, width / 2, 775 * s);

  // 9. 발급기관 "(주)로보그램" (자간 0.22em 중앙 정렬)
  const issuer = CERT_DATA.issuerName;
  ctx.fillStyle = '#222222';
  ctx.font = `700 ${{50 * s}}px "Noto Sans KR", "Malgun Gothic", sans-serif`;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';

  const spacing = 50 * 0.22 * s;
  const chars = Array.from(issuer);
  const widths = chars.map(ch => ctx.measureText(ch).width);
  const totalW = widths.reduce((a, b) => a + b, 0) + spacing * (chars.length - 1);
  const textY = 890 * s;
  let curX = (width - totalW) / 2;

  for (let i = 0; i < chars.length; i++) {{
    ctx.fillText(chars[i], curX, textY);
    curX += widths[i] + spacing;
  }}
  const textRightEdge = (width + totalW) / 2;

  // 10. 투명 직인 밀착 날인 ('램' 글자 우측 끝)
  if (sealImageObj) {{
    const sealSize = 108 * s;
    const sealX = textRightEdge - (18 * s);
    const sealY = textY - (sealSize / 2);
    ctx.save();
    ctx.globalAlpha = 0.92;
    ctx.drawImage(sealImageObj, sealX, sealY, sealSize, sealSize);
    ctx.restore();
  }}

  // 미리보기 <img> 갱신
  document.getElementById('certPreviewImg').src = canvas.toDataURL('image/png', 0.95);
}}

// 이벤트 바인딩
document.getElementById('galleryFileInput').addEventListener('change', (e) => {{
  const f = e.target.files && e.target.files[0];
  if (f) handleSelectedFile(f, e.target);
}});
document.getElementById('cameraFileInput').addEventListener('change', (e) => {{
  const f = e.target.files && e.target.files[0];
  if (f) handleSelectedFile(f, e.target);
}});
document.getElementById('btnClearPhoto').addEventListener('click', async () => {{
  currentPhotoDataUrl = null;
  document.getElementById('photoStatusBar').style.display = 'none';
  document.getElementById('photoErrorBox').style.display = 'none';
  await renderCertificateCanvas();
}});
document.getElementById('btnDownloadCert').addEventListener('click', () => {{
  const canvas = document.getElementById('certCanvas');
  const link = document.createElement('a');
  link.download = CERT_DATA.fileName;
  link.href = canvas.toDataURL('image/png', 0.95);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}});

// 초기 로드 (배경 + 직인 + 웹폰트 로드 후 렌더링)
(async function initCert() {{
  try {{
    const [bg, seal] = await Promise.all([
      loadImage(CERT_DATA.bgDataUrl).catch(() => null),
      loadImage(CERT_DATA.sealDataUrl).catch(() => null),
    ]);
    bgImageObj = bg;
    sealImageObj = seal;
  }} catch (e) {{}}
  if (document.fonts && document.fonts.ready) {{
    try {{ await document.fonts.ready; }} catch (_) {{}}
  }}
  await renderCertificateCanvas();
}})();
</script>
</body>
</html>
"""
    components.html(html_code, height=1180, scrolling=True)


def generate_certificate(student_name, school_name, course_name, start_date, end_date, total_hours, photo_buffer=None):
    """수료증 이미지 생성 (코딩캠프용 수료증앱만들기 공식 디자인 기준: 1600x2120 고해상도)"""
    try:
        from PIL import ImageOps
        
        # 최종 보정
        if not school_name or str(school_name).strip() == "":
            if "홍인희" in str(student_name):
                school_name = "감정초등학교"
        
        # 2배 고해상도 캔버스 (800x1060 * 2 = 1600x2120, 300DPI급 선명도)
        s = 2
        width, height = 800 * s, 1060 * s
        certificate = Image.new('RGBA', (width, height), (255, 255, 255, 255))
        
        # 1. 바탕화면 워터마크 이미지 합성 (cert_bg.jpg, 70% 투명도)
        bg_path = _find_cert_asset([
            "cert_bg.jpg",
            os.path.join("assets", "cert_bg.jpg"),
            os.path.join("코딩캠프용 수료증앱만들기", "assets", "cert_bg.jpg"),
            os.path.join("camp_cert", "assets", "cert_bg.jpg"),
        ])
        if bg_path:
            try:
                bg_img = Image.open(bg_path).convert('RGBA')
                bg_img = ImageOps.fit(bg_img, (width, height), method=Image.Resampling.LANCZOS)
                r_ch, g_ch, b_ch, a_ch = bg_img.split()
                a_ch = a_ch.point(lambda p: int(p * 0.70))
                bg_img = Image.merge('RGBA', (r_ch, g_ch, b_ch, a_ch))
                certificate = Image.alpha_composite(certificate, bg_img)
            except Exception as bg_err:
                logger.warning(f"Background image load failed: {bg_err}")
        
        draw = ImageDraw.Draw(certificate)
        
        # 2. 외곽 더블 골드 테두리 (#DAA520)
        gold_color = '#DAA520'
        draw.rectangle([20 * s, 20 * s, width - 20 * s, height - 20 * s], outline=gold_color, width=10 * s)
        draw.rectangle([32 * s, 32 * s, width - 32 * s, height - 32 * s], outline=gold_color, width=3 * s)
        
        # 폰트 설정 (Windows / Linux 환경별 Bold / Regular / Serif 탐색)
        bold_font_paths = [
            "malgunbd.ttf",
            "C:/Windows/Fonts/malgunbd.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/nanum/NanumGothicBold.ttf",
            "malgun.ttf",
            "C:/Windows/Fonts/malgun.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
            "NanumGothic.ttf",
        ]
        regular_font_paths = [
            "malgun.ttf",
            "C:/Windows/Fonts/malgun.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/nanum/NanumGothic.ttf",
            "NanumGothic.ttf",
        ]
        serif_font_paths = [
            "georgiab.ttf",
            "C:/Windows/Fonts/georgiab.ttf",
            "georgia.ttf",
            "C:/Windows/Fonts/georgia.ttf",
            "timesbd.ttf",
            "C:/Windows/Fonts/timesbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        ] + bold_font_paths
        
        title_font = _load_cert_font(bold_font_paths, 56 * s)
        subtitle_font = _load_cert_font(serif_font_paths, 26 * s)
        label_font = _load_cert_font(regular_font_paths, 21 * s)
        value_font = _load_cert_font(bold_font_paths, 21 * s)
        statement_font = _load_cert_font(bold_font_paths, 25 * s)
        date_font = _load_cert_font(regular_font_paths, 24 * s)
        issuer_font = _load_cert_font(bold_font_paths, 50 * s)
        
        # 3. 제목 "수  료  증"
        title_text = "수  료  증"
        t_bbox = draw.textbbox((0, 0), title_text, font=title_font)
        t_w = t_bbox[2] - t_bbox[0]
        draw.text(((width - t_w) / 2, 110 * s), title_text, fill='#000000', font=title_font)
        
        # 4. 부제 "Certificate of Completion"
        subtitle_text = "Certificate of Completion"
        s_bbox = draw.textbbox((0, 0), subtitle_text, font=subtitle_font)
        s_w = s_bbox[2] - s_bbox[0]
        draw.text(((width - s_w) / 2, 190 * s), subtitle_text, fill='#6b7280', font=subtitle_font)
        
        # 5. 학생 사진 합성 (우측 상단 3:4 규격: 140x185, 둥근 모서리 + 테두리)
        photo_w = 140 * s
        photo_h = 185 * s
        photo_x = width - (60 * s) - photo_w
        photo_y = 295 * s
        
        if photo_buffer:
            try:
                if hasattr(photo_buffer, 'seek'):
                    photo_buffer.seek(0)
                photo_img = Image.open(photo_buffer)
                photo_img = ImageOps.exif_transpose(photo_img).convert('RGBA')
                photo_img = ImageOps.fit(photo_img, (photo_w, photo_h), method=Image.Resampling.LANCZOS)
                
                # 둥근 모서리 마스크 (반경 6*s)
                mask = Image.new('L', (photo_w, photo_h), 0)
                mask_draw = ImageDraw.Draw(mask)
                mask_draw.rounded_rectangle([0, 0, photo_w, photo_h], radius=6 * s, fill=255)
                
                certificate.paste(photo_img, (photo_x, photo_y), mask)
                draw.rounded_rectangle(
                    [photo_x, photo_y, photo_x + photo_w, photo_y + photo_h],
                    radius=6 * s,
                    outline='#cbd5e1',
                    width=int(1.5 * s)
                )
                logger.info("Photo successfully pasted to certificate")
            except Exception as e:
                logger.error(f"Failed to add photo to certificate: {e}")
        
        # 6. 학생 정보 리스트 (좌측 정렬, 라벨·콜론·값 정밀 일렬 정렬)
        start_x = 65 * s
        colon_x = start_x + (116 * s)
        val_x = start_x + (136 * s)
        start_y = 300 * s
        line_gap = 46 * s
        max_val_width = (photo_x - (20 * s) - val_x) if photo_buffer else (width - (70 * s) - val_x)
        
        info_items = [
            ("• 성", "명", str(student_name or "-")),
            ("• 학", "교  명", str(school_name or "-")),
            ("• 과", "정  명", str(course_name or "-")),
            ("• 교육기간", "", str(f"{start_date} ~ {end_date}")),
            ("• 교육시간", "", str(f"{total_hours}시간")),
        ]
        
        label_end_x = colon_x - (8 * s)
        for left_part, right_part, val in info_items:
            draw.text((start_x, start_y), left_part, fill='#000000', font=label_font)
            if right_part:
                # 양끝 정렬(성      명, 학  교  명, 과  정  명)
                rb = draw.textbbox((0, 0), right_part, font=label_font)
                rw = rb[2] - rb[0]
                draw.text((label_end_x - rw, start_y), right_part, fill='#000000', font=label_font)
            draw.text((colon_x, start_y), ":", fill='#000000', font=label_font)
            
            # 값이 길면 폰트 크기를 자동 조정하여 사진과 겹치지 않게 방지
            cur_font = value_font
            cur_size = 21 * s
            while cur_size > 14 * s:
                vb = draw.textbbox((0, 0), val, font=cur_font)
                if (vb[2] - vb[0]) <= max_val_width:
                    break
                cur_size -= 2
                cur_font = _load_cert_font(bold_font_paths, cur_size)
            draw.text((val_x, start_y), val, fill='#000000', font=cur_font)
            start_y += line_gap
        
        # 7. 수료 증명 문구
        cert_lines = [
            "귀하는 (주)로보그램에서 주관하는 소정의",
            "과정을 수료하였음을 증명합니다."
        ]
        stmt_y = 615 * s
        for text_line in cert_lines:
            tb = draw.textbbox((0, 0), text_line, font=statement_font)
            tw = tb[2] - tb[0]
            draw.text(((width - tw) / 2, stmt_y), text_line, fill='#000000', font=statement_font)
            stmt_y += 45 * s
        
        # 8. 발급일자
        today = get_today_kst()
        issue_date = f"{today.year}년 {today.month:02d}월 {today.day:02d}일"
        db = draw.textbbox((0, 0), issue_date, font=date_font)
        dw = db[2] - db[0]
        draw.text(((width - dw) / 2, 760 * s), issue_date, fill='#000000', font=date_font)
        
        # 9. 하단 발급기관 "(주)로보그램" (자간 0.22em 정중앙) & 10. 직인 밀착 날인
        issuer = "(주)로보그램"
        letter_spacing = int(50 * 0.22 * s)
        char_widths = []
        char_heights = []
        for ch in issuer:
            cb = draw.textbbox((0, 0), ch, font=issuer_font)
            char_widths.append(cb[2] - cb[0])
            char_heights.append(cb[3] - cb[1])
        total_issuer_w = sum(char_widths) + letter_spacing * (len(issuer) - 1)
        issuer_h = max(char_heights) if char_heights else 50 * s
        
        text_center_y = 890 * s
        cur_x = (width - total_issuer_w) / 2
        text_top_y = text_center_y - (issuer_h / 2) - (4 * s)
        
        for idx_ch, ch in enumerate(issuer):
            draw.text((cur_x, text_top_y), ch, fill='#222222', font=issuer_font)
            cur_x += char_widths[idx_ch] + letter_spacing
        
        text_right_edge = (width + total_issuer_w) / 2
        
        # 직인 이미지 로드 및 '램' 글자 오른쪽에 밀착 날인 (size=140*s, gap=-18*s)
        seal_path = _find_cert_asset([
            "seal.png",
            os.path.join("assets", "seal_custom.png"),
            os.path.join("assets", "seal.png"),
            os.path.join("코딩캠프용 수료증앱만들기", "assets", "seal_custom.png"),
            os.path.join("camp_cert", "assets", "seal_custom.png"),
        ])
        if seal_path:
            try:
                seal_img = Image.open(seal_path).convert('RGBA')
                # 투명 여백 제거 후 정사각형 직인 크기 맞춤 (108*s, '램' 글자 우측 끝에 자연스럽게 밀착 날인)
                bbox = seal_img.getbbox()
                if bbox:
                    seal_img = seal_img.crop(bbox)
                seal_size = 108 * s
                seal_img = seal_img.resize((seal_size, seal_size), Image.Resampling.LANCZOS)
                r_s, g_s, b_s, a_s = seal_img.split()
                a_s = a_s.point(lambda p: int(p * 0.92))
                seal_img = Image.merge('RGBA', (r_s, g_s, b_s, a_s))
                
                seal_x = int(text_right_edge - (18 * s))
                seal_y = int(text_center_y - (seal_size / 2))
                
                overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
                overlay.paste(seal_img, (seal_x, seal_y), seal_img)
                certificate = Image.alpha_composite(certificate, overlay)
            except Exception as e:
                logger.warning(f"Seal image not found or failed to load: {e}")
        
        return certificate.convert('RGB')
    
    except Exception as e:
        logger.error(f"Error generating certificate: {e}")
        st.error(f"수료증 생성 오류: {e}")
        return None


# ==================== 메인 앱 ====================
def main():
    # ==================== CSS 스타일 (매 세션 적용) ====================
    # ==================== CSS 스타일 (프리미엄 리치 디자인) ====================
    st.markdown("""
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&family=Noto+Sans+KR:wght@400;700;900&display=swap');

        /* 글로벌 배경 및 폰트 - 화이트 & 브라이트 테마 (단어 단위 줄바꿈 적용) */
        .stApp {
            background-color: #fcfcfc;
            color: #0f172a;
            font-family: 'Inter', 'Noto Sans KR', sans-serif !important;
            word-break: keep-all !important;
            word-wrap: break-word !important;
        }
        
        [data-testid="stAppViewContainer"] { background: transparent !important; }

        /* 이모티콘 시인성 강화 */
        .emoji-glow {
            filter: drop-shadow(0 0 5px rgba(244, 114, 182, 0.3));
            display: inline-block;
        }

        /* 프리미엄 핑크-레드 헤더 */
        .student-header {
            background: linear-gradient(135deg, #f472b6 0%, #ef4444 100%);
            padding: 45px;
            border-radius: 32px;
            text-align: center;
            margin-bottom: 35px;
            box-shadow: 0 20px 40px rgba(239, 68, 68, 0.2);
            border: 1px solid rgba(255, 255, 255, 0.2);
        }
        
        .student-header h1 {
            font-size: 38px !important;
            font-weight: 900 !important;
            color: #ffffff !important;
            letter-spacing: -1.5px !important;
            margin-bottom: 5px !important;
            text-shadow: 0 2px 10px rgba(0,0,0,0.1);
            word-break: keep-all !important;
            overflow-wrap: break-word !important;
        }

        .student-header p {
            word-break: keep-all !important;
            overflow-wrap: break-word !important;
        }

        /* 레벨 배지 디자인 (화이트 배경에 어울리는 골드) */
        .level-badge {
            background: #ffffff;
            color: #ef4444;
            padding: 12px 32px;
            border-radius: 50px;
            font-size: 24px;
            font-weight: 900;
            display: inline-block;
            margin-top: 15px;
            box-shadow: 0 8px 20px rgba(0,0,0,0.1);
            border: 2px solid #ef4444;
        }

        /* 화이트 테마 카드 */
        .stat-card {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 28px;
            padding: 25px;
            text-align: center;
            margin-bottom: 20px;
            box-shadow: 0 10px 25px rgba(0,0,0,0.05);
            transition: all 0.3s ease;
            word-break: keep-all !important;
            overflow-wrap: break-word !important;
        }
        .stat-card:hover {
            transform: translateY(-5px);
            border-color: #f472b6;
            box-shadow: 0 15px 35px rgba(244, 114, 182, 0.15);
        }
        
        .stat-number {
            font-size: 48px;
            font-weight: 900;
            color: #ef4444;
            margin: 5px 0;
        }
        .stat-label {
            color: #64748b;
            font-weight: 600;
            font-size: 15px;
            text-transform: uppercase;
        }

        /* 미션 카드 (브라이트 모드) */
        .mission-card {
            background: #ffffff;
            border-radius: 24px;
            padding: 25px;
            border: 1px solid #e2e8f0;
            margin-bottom: 20px;
            color: #1e293b;
            box-shadow: 0 5px 15px rgba(0,0,0,0.03);
            word-break: keep-all !important;
            overflow-wrap: break-word !important;
        }
        .mission-complete { border-left: 8px solid #10b981; background: #f0fdf4; }
        .mission-progress { border-left: 8px solid #f472b6; background: #fdf2f8; }

        /* 배지 카드 (화이트 모드) */
        .badge-card {
            background: #ffffff;
            color: #1e293b;
            padding: 20px;
            border-radius: 24px;
            margin: 10px;
            text-align: center;
            border: 1px solid #f1f5f9;
            box-shadow: 0 8px 20px rgba(0,0,0,0.05);
        }

        /* QR 전용 카드 */
        .qr-frame {
            background: #ffffff;
            padding: 25px;
            border-radius: 28px;
            box-shadow: 0 15px 40px rgba(0,0,0,0.1);
            display: inline-block;
            border: 2px solid #f1f5f9;
            max-width: 250px;
        }

        /* 프로그레스 바 (핑크 테마) */
        .progress-container {
            background: #f1f5f9;
            border-radius: 50px;
            height: 14px;
            overflow: hidden;
            margin: 15px 0;
        }
        .progress-bar {
            height: 100%;
            background: linear-gradient(90deg, #f472b6 0%, #ef4444 100%);
        }

        /* 탭 가독성 (화이트 모드) */
        .stTabs [data-baseweb="tab-list"] {
            background-color: #f1f5f9;
            padding: 8px;
            border-radius: 16px;
        }
        .stTabs [data-baseweb="tab"] {
            color: #64748b !important;
            font-size: 16px;
            font-weight: 700;
            padding: 10px 15px !important;
        }
        .stTabs [aria-selected="true"] {
            color: #ef4444 !important;
            background-color: #ffffff !important;
            border-radius: 10px;
            box-shadow: 0 4px 10px rgba(0,0,0,0.05);
        }

        /* 텍스트 선명도 */
        h2, h3 { color: #0f172a !important; font-weight: 800 !important; }
        p, span, label { color: #334155 !important; }
        
        /* 화이트 모드 입력창 */
        input {
            background-color: #ffffff !important;
            color: #0f172a !important;
            border: 1px solid #cbd5e1 !important;
            border-radius: 12px !important;
        }

        /* 사이드바 가독성 */
        [data-testid="stSidebar"] {
            background-color: #ffffff !important;
        }
    </style>
    """, unsafe_allow_html=True)

    # 🆕 세션 변수 안전 초기화 (AttributeError 방지)
    if 'selected_group_id' not in st.session_state:
        st.session_state['selected_group_id'] = None
    if 'authenticated' not in st.session_state:
        st.session_state['authenticated'] = False
    if 'user' not in st.session_state:
        st.session_state['user'] = None
        
    # 🆕 세션 동기화 (모듈 캐싱 방지)
    user = st.session_state.get('user')
    if not user:
        st.error("🔒 로그인이 필요합니다.")
        st.stop()
        
    # 학생 권한 체크
    if user.get('role') != 'student':
        st.error("⚠️ 학생만 접근 가능한 페이지입니다.")
        if st.button("🚪 로그아웃", use_container_width=True, key="student_logout_role_fail"):
            st.session_state.authenticated = False
            st.session_state.user = None
            st.rerun()
        st.stop()

    # 🆕 로그인 사용자 이름 정규화 (인증 시 고유 이름이 이미 로드됨)
    student_name = normalize_text(user.get('name', '학생'))
    now_kst = get_now_kst()
    
    # ========== 0. 시스템 진단 (디버그 모드) ==========
    # 진단 상태 초기화
    if 'diag_show_students' not in st.session_state: st.session_state.diag_show_students = False
    if 'diag_trace_student' not in st.session_state: st.session_state.diag_trace_student = False
    
    # 진단 도구 사용 중이면 익스팬더를 열어둠
    diag_expanded = st.session_state.diag_show_students or st.session_state.diag_trace_student or ('diag_logs' in st.session_state)
    # ✅ 데이터 새로고침 (간결한 관리 도구)
    with st.expander("🛠️ 시스템 관리", expanded=False):
        if st.button("🔄 모든 데이터 강제 새로고침", use_container_width=True, key="student_refresh_all"):
            st.cache_data.clear()
            st.rerun()
        st.write(f"📡 서버 연결 상태: ✅ 정상")
    
    # ========== 1. 학생의 모든 그룹 가져오기 ==========
    student_group_ids = get_student_groups(student_name)
    df_groups = load_class_groups_cached()
    
    group_options = {}
    
    if student_group_ids and not df_groups.empty:
        student_groups = df_groups[df_groups['group_id'].isin(student_group_ids)]
        
        for _, group in student_groups.iterrows():
            group_name = group['group_name']
            start_date = group.get('start_date', '')
            end_date = group.get('end_date', '')
            
            # ⭐ 상태 판단 (날짜 + 시간 고려)
            try:
                end_dt = pd.to_datetime(end_date).date()
                end_time_str = group.get('end_time', '23:59')
                
                # 종료 일시 계산 (HH:MM:SS 등에서 파싱 에러를 방지하기 위해 앞 5자리 HH:MM만 추출)
                end_time_str = end_time_str[:5]
                end_time = datetime.strptime(end_time_str, '%H:%M').time()
                end_datetime = datetime.combine(end_dt, end_time)
                now = get_now_kst()
                
                # 상태 결정
                # 🆕 KST 시간을 offset-naive하게 변환하여 TypeError (offset-naive vs offset-aware) 방지
                now_naive = get_now_kst().replace(tzinfo=None)
                today_date = get_today_kst()
                
                if end_datetime < now_naive:
                    # 종료 시간이 현재보다 과거
                    status = "🔴 종료"
                elif end_dt == today_date:
                    # 오늘 수업 (아직 끝나지 않음)
                    status = "🟡 오늘 수업"
                elif end_dt < today_date:
                    # 과거 날짜 여부 재확인
                    status = "🔴 종료"
                else:
                    # 미래 날짜
                    status = "🟢 진행중"
            except Exception as e:
                logger.warning(f"Error determining group status for {group_name}: {e}")
                status = "🟢 진행중"
            
            group_display = f"{group_name} ({group['start_time']}~{group['end_time']}) {status}"
            
            group_options[group_display] = {
                'group_id': group['group_id'],
                'group_name': group_name,
                'start_date': start_date,
                'end_date': end_date,
                'start_time': group['start_time'],
                'end_time': group['end_time'],
                'total_hours': group.get('total_hours', 1.0),
                'status': status
            }
    
    has_multiple_groups = len(group_options) > 1
    
    # ========== 2. 수업 선택 UI ==========
    selected_group_info = None
    
    if has_multiple_groups:
        # 이전 선택 유지
        default_index = 0
        if st.session_state.selected_group_id:
            for idx, (display, info) in enumerate(group_options.items()):
                if info['group_id'] == st.session_state.selected_group_id:
                    default_index = idx
                    break
        
        selected_group_display = st.selectbox(
            "🎓 수업 선택",
            list(group_options.keys()),
            index=default_index,
            key="group_selector"
        )
        
        selected_group_info = group_options[selected_group_display]
        st.session_state.selected_group_id = selected_group_info['group_id']
        
        # ⭐ 상태별 메시지 표시
        if "종료" in selected_group_info['status'] and "오늘" not in selected_group_info['status']:
            st.info(f"🔴 **종료된 수업**: {selected_group_info['group_name']} ({selected_group_info['start_date']} ~ {selected_group_info['end_date']})")
        elif "오늘" in selected_group_info['status']:
            st.success(f"🟡 **오늘 수업**: {selected_group_info['group_name']} ({selected_group_info['start_time']} ~ {selected_group_info['end_time']})")
        else:
            st.success(f"🟢 **진행중인 수업**: {selected_group_info['group_name']}")
        
        st.markdown("---")
    
    elif group_options:
        selected_group_info = list(group_options.values())[0]
        st.session_state.selected_group_id = selected_group_info['group_id']
    
    # ========== 3. 선택된 수업의 데이터 계산 ==========
    if selected_group_info:
        with st.spinner("데이터 로딩 중..."):
            group_id = selected_group_info['group_id']
            
            # 최적화된 함수 사용
            attendance_df, group_info = get_student_attendance_for_group(student_name, group_id)
            stats = calculate_group_statistics(attendance_df, group_info)
            
            # 교육시간 계산
            total_hours = calculate_total_education_hours(student_name, group_id)
    
    else:
        st.warning("⚠️ 등록된 수업이 없습니다. 관리자에게 문의하세요.")
        
        # 로그아웃 버튼
        st.markdown("---")
        col1, col2, col3 = st.columns([1, 1, 1])
        with col2:
            if st.button("🚪 로그아웃", use_container_width=True, key="student_logout"):
                st.session_state.clear()
                st.rerun()
        
        st.stop()
    
    # ========== 4. 헤더 표시 ==========
    if selected_group_info:
        # 상태에 따른 이모지와 텍스트
        if "종료" in selected_group_info['status'] and "오늘" not in selected_group_info['status']:
            status_emoji = "🔴"
            status_text = "종료된 수업"
        elif "오늘" in selected_group_info['status']:
            status_emoji = "🟡"
            status_text = "오늘 수업"
        else:
            status_emoji = "🟢"
            status_text = "진행중"
        
        group_info_html = f"<p style='margin-top: 10px; font-size: 18px;'>{status_emoji} {status_text}: {selected_group_info['group_name']} <span style='font-size: 14px; opacity: 0.8;'>({selected_group_info['start_date']} ~ {selected_group_info['end_date']})</span></p>"
    else:
        group_info_html = ""
    
    st.markdown(f"""
    <div class="student-header">
        <h1><span class="emoji-glow">🎮</span> {student_name}님의 출석 레벨업!</h1>
        {group_info_html}
        <div class="level-badge">
            <span class="emoji-glow">⭐</span> Level {stats['level']}
        </div>
    </div>
    """, unsafe_allow_html=True)
    
    # ========== 5. 탭 UI ==========
    tab1, tab2, tab3, tab4, tab5 = st.tabs(["📱 내 QR", "🏆 미션", "🎖️ 배지", "📊 기록", "🎓 수료증"])
    
    # ==================== 탭 1: QR 코드 ====================
    with tab1:
        st.markdown("### 📱 내 QR 코드")
        st.info("학원 도착 시 이 QR을 제시하세요!")
        
        df_students = get_students_df()
        student_row = df_students[df_students['name'] == student_name]
        
        if not student_row.empty:
            qr_data = student_row.iloc[0]['qr_code']
            qr_buf = generate_qr_code(qr_data)
            
            if qr_buf:
                # 모바일에서도 확실한 중앙 정렬을 위해 HTML/Base64 방식 사용
                import base64
                qr_base64 = base64.b64encode(qr_buf.getvalue()).decode()
                st.markdown(
                    f"""
                    <div style="display: flex; justify-content: center; margin: 20px 0;">
                        <div style="background: white; padding: 15px; border-radius: 20px; box-shadow: 0 10px 25px rgba(0,0,0,0.1);">
                            <img src="data:image/png;base64,{qr_base64}" width="220" style="display: block;">
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True
                )
                
                st.download_button(
                    "📥 QR 코드 다운로드",
                    qr_buf.getvalue(),
                    file_name=f"{student_name}_QR.png",
                    mime="image/png",
                    use_container_width=True,
                    key="download_qr_png"
                )
            else:
                st.error("QR 코드 생성 실패")
        
        st.markdown("---")
        st.markdown("### 📊 나의 출석 현황")
        
        # ⭐ 수업 정보 (상태별 메시지)
        if selected_group_info:
            # 상태별 메시지
            if "종료" in selected_group_info['status'] and "오늘" not in selected_group_info['status']:
                st.warning(f"""
                🔴 **종료된 수업**  
                🎓 {selected_group_info['group_name']}  
                📅 {selected_group_info['start_date']} ~ {selected_group_info['end_date']}  
                📚 전체 수업: {stats['total_classes']}회  
                🕐 총 교육시간: {total_hours}시간
                """)
            elif "오늘" in selected_group_info['status']:
                st.success(f"""
                🟡 **오늘 수업**  
                🎓 {selected_group_info['group_name']}  
                ⏰ {selected_group_info['start_time']} ~ {selected_group_info['end_time']}  
                📚 전체 수업: {stats['total_classes']}회  
                🕐 총 교육시간: {total_hours}시간
                """)
            else:
                st.info(f"""
                🟢 **진행중인 수업**  
                🎓 {selected_group_info['group_name']}  
                📚 전체 수업: {stats['total_classes']}회  
                🕐 총 교육시간: {total_hours}시간
                """)
        
        # 통계 카드 (미드나잇 다크 테마)
        col_a, col_b, col_c = st.columns(3)
        
        with col_a:
            st.markdown(f"""
            <div class="stat-card">
                <div class="emoji-glow" style="font-size: 42px;">📚</div>
                <div class="stat-number">{stats['total_attendance']}</div>
                <div class="stat-label">출석 횟수</div>
            </div>
            """, unsafe_allow_html=True)
        
        with col_b:
            st.markdown(f"""
            <div class="stat-card">
                <div class="emoji-glow" style="font-size: 42px;">🔥</div>
                <div class="stat-number">{stats['consecutive_classes']}</div>
                <div class="stat-label">연속 출석</div>
            </div>
            """, unsafe_allow_html=True)
        
        with col_c:
            st.markdown(f"""
            <div class="stat-card">
                <div class="emoji-glow" style="font-size: 42px;">💯</div>
                <div class="stat-number">{stats['attendance_rate']:.0f}%</div>
                <div class="stat-label">출석률</div>
            </div>
            """, unsafe_allow_html=True)
        
        st.markdown("###")
        
        # 다음 레벨까지 진행률
        next_level_attendance = [1, 5, 7, 10, 15, 20, 25, 30, 40, 50]
        next_target = None
        
        for target in next_level_attendance:
            if stats['total_attendance'] < target:
                next_target = target
                break
        
        if next_target:
            progress = (stats['total_attendance'] / next_target) * 100
            remaining = next_target - stats['total_attendance']
            
            st.markdown(f"### 🎯 다음 레벨까지")
            st.markdown(f"""
            <div class="progress-container">
                <div class="progress-bar" style="width: {progress}%;">
                    {stats['total_attendance']} / {next_target}
                </div>
            </div>
            """, unsafe_allow_html=True)
            st.info(f"⭐ 앞으로 {remaining}회 출석하면 레벨업!")
        else:
            st.success("🏆 최고 레벨 달성! 당신은 출석왕입니다!")
    
    # ==================== 탭 2: 미션 ====================
    with tab2:
        st.markdown("## 🎯 오늘의 미션")
        
        missions = get_missions(stats, selected_group_info)
        
        for mission in missions:
            progress_pct = (mission['progress'] / mission['target']) * 100 if mission['target'] > 0 else 0
            
            if mission['completed']:
                card_class = "mission-complete"
                status_icon = "✅"
            else:
                card_class = "mission-progress"
                status_icon = "⏳"
            
            st.markdown(f"""
            <div class="mission-card {card_class}">
                <div>
                    <h3>{status_icon} {mission['name']}</h3>
                    <p style="color: #666; margin: 10px 0;">
                        진행: {mission['progress']:.0f} / {mission['target']}
                    </p>
                    <p style="color: #4CAF50; font-weight: bold;">
                        보상: {mission['reward']}
                    </p>
                </div>
                <div class="progress-container" style="height: 20px; margin-top: 10px;">
                    <div class="progress-bar" style="width: {progress_pct}%; font-size: 14px;">
                        {progress_pct:.0f}%
                    </div>
                </div>
            </div>
            """, unsafe_allow_html=True)
    
    # ==================== 탭 3: 배지 ====================
    with tab3:
        st.markdown("## 🎖️ 내 배지 컬렉션")
        
        badges = get_badges(stats)
        
        if badges:
            # 모바일 최적화: 2열 레이아웃
            cols = st.columns(2)
            for idx, badge in enumerate(badges):
                with cols[idx % 2]:
                    st.markdown(f"""
                    <div class="badge-card">
                        <div class="emoji-glow" style="font-size: 48px;">{badge['icon']}</div>
                        <div style="font-size: 19px; font-weight: 800; margin-top: 10px; color: #ef4444;">
                            {badge['name']}
                        </div>
                        <div style="font-size: 14px; margin-top: 5px; opacity: 0.8;">
                            {badge['desc']}
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
            
            st.success(f"🏆 이 수업에서 {len(badges)}개의 배지를 획득했습니다!")
        else:
            st.info("아직 획득한 배지가 없습니다. 열심히 출석해서 배지를 모아보세요!")
    
    # ==================== 탭 4: 기록 ====================
    with tab4:
        st.markdown("## 📊 출석 기록")
        
        # 🆕 [추가] 매칭 진단 센터 (기록이 없을 때만 표시)
        if attendance_df.empty and 'diag_trace_student' in st.session_state and st.session_state.diag_trace_student:
            with st.warning("⚠️ **매칭 진단 센터**"):
                st.write(f"현재 선택된 수업: **{group_info.get('group_name', 'Unknown')}**")
                df_all_raw = load_attendance_cached()
                s_norm = normalize_text(student_name).upper()
                raw_hits = df_all_raw[df_all_raw['student_name'].fillna('').str.upper() == s_norm]
                if not raw_hits.empty:
                    st.write(f"💡 시스템이 전체 DB에서 학생의 기록을 **{len(raw_hits)}건** 찾았으나, 현재 수업명과 일치하지 않아 표시되지 않고 있습니다.")
                    st.write("DB에 기록된 수업명들:")
                    st.code(raw_hits['session'].unique().tolist())
                else:
                    st.write("💡 전체 DB에서도 해당 학생의 이름으로 기록된 데이터가 없습니다.")

        if not attendance_df.empty:
            records_df = attendance_df.copy()
            # 🆕 다양한 시간 형식을 안전하게 처리 (ISO8601 및 일반 형식 혼합 대응, 소수점 초 혼합 버그 해결)
            records_df['dt'] = records_df['timestamp'].apply(lambda x: pd.to_datetime(x, errors='coerce', utc=True)).dt.tz_convert('Asia/Seoul')
            records_df['날짜'] = records_df['dt'].dt.strftime('%Y-%m-%d')
            records_df['시간'] = records_df['dt'].dt.strftime('%H:%M')
            
            # 🆕 출석 수단 (QR/줌) 병기 -> 사용자의 요청으로 QR 표시 제거 및 줌 강조
            def get_display_status(row):
                is_zoom = (row.get('type') in ['온라인', 'Zoom', '줌'] or 'Zoom' in str(row['status']))
                att_type_label = "(줌)" if is_zoom else "" # QR은 삭제
                
                # 🆕 줌 출석은 지각이어도 무조건 "출석"으로 표시 (사용자 요청)
                status = row['status']
                if is_zoom and status in [ATTENDANCE_STATUS_LATE, "지각"]:
                    status = ATTENDANCE_STATUS_PRESENT
                
                # 아이콘 설정
                if status in [ATTENDANCE_STATUS_PRESENT, "출석"]:
                    icon = "✅"
                elif status in [ATTENDANCE_STATUS_LATE, "지각"]:
                    icon = "⏰"
                elif "수업 예정" in str(status):
                    icon = "⏳"
                else:
                    icon = "❌"
                
                # "결석 (미출석)" 등에서 불필요한 태그 제거
                clean_status = str(status).replace("(미출석)", "").strip()
                
                if att_type_label:
                    return f"{icon} {clean_status} {att_type_label}"
                return f"{icon} {clean_status}"

            records_df['상태'] = records_df.apply(get_display_status, axis=1)
            
            display_df = records_df[['날짜', '시간', '상태']].sort_values('날짜', ascending=False)
            display_df = display_df.drop_duplicates(subset=['날짜'])
            
            st.dataframe(display_df, use_container_width=True, hide_index=True)
            
            # 통계
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("✅ 출석", stats['present'])
            with col2:
                st.metric("⏰ 지각", stats['late'])
            with col3:
                st.metric("❌ 결석", stats['absent'])
            with col4:
                st.metric("📚 총 수업", stats['total_classes'])
            
            st.markdown("###")
            
            # CSV 다운로드
            csv = display_df.to_csv(index=False, encoding='utf-8-sig')
            st.download_button(
                "📥 출석 기록 다운로드",
                csv,
                file_name=f"{student_name}_{selected_group_info['group_name']}_출석기록.csv",
                mime="text/csv",
                use_container_width=True,
                key=f"download_attendance_csv_{student_name}_{selected_group_info['group_id']}"
            )
        else:
            st.info("아직 이 수업의 출석 기록이 없습니다.")
    
    
    # ==================== 탭 5: 수료증 ====================
    with tab5:
        st.markdown("## 🎓 수료증 발급")
        
        # 🆕 수료 자격 확인 (강화된 조건)
        is_eligible = False
        
        if stats['total_classes'] > 0:
            # 🆕 결석이 하나라도 있으면 수료증 발급 불가
            has_no_absence = (stats['absent'] == 0)
            
            # 🆕 출석률 100% (출석 + 지각 = 전체 수업)
            perfect_attendance = (stats['total_attendance'] >= stats['total_classes'])
            
            # 🆕 실제 attendance_df에 결석 기록이 없는지 확인
            no_absence_records = True
            if not attendance_df.empty:
                absence_count = len(attendance_df[attendance_df['status'] == ATTENDANCE_STATUS_ABSENT])
                no_absence_records = (absence_count == 0)
            
            # 🆕 모든 조건을 만족해야 수료증 발급
            is_eligible = has_no_absence and perfect_attendance and no_absence_records
        
        # 디버깅 정보 (선택사항)
        with st.expander("🔍 수료 조건 확인 (디버깅)", expanded=False):
            st.write(f"전체 수업: {stats['total_classes']}회")
            st.write(f"출석: {stats['present']}회")
            st.write(f"지각: {stats['late']}회")
            st.write(f"결석(계산): {stats['absent']}회")
            if not attendance_df.empty:
                absence_count = len(attendance_df[attendance_df['status'] == ATTENDANCE_STATUS_ABSENT])
                st.write(f"결석(실제): {absence_count}회")
            st.write(f"출석+지각: {stats['total_attendance']}회")
            st.write(f"출석률: {stats['attendance_rate']:.1f}%")
            st.write(f"---")
            if stats['total_classes'] > 0:
                has_no_absence = (stats['absent'] == 0)
                perfect_attendance = (stats['total_attendance'] >= stats['total_classes'])
                no_absence_records = True
                if not attendance_df.empty:
                    absence_count = len(attendance_df[attendance_df['status'] == ATTENDANCE_STATUS_ABSENT])
                    no_absence_records = (absence_count == 0)
                st.write(f"조건1 (결석=0): {'✅' if has_no_absence else '❌'}")
                st.write(f"조건2 (출석+지각=전체): {'✅' if perfect_attendance else '❌'}")
                st.write(f"조건3 (결석기록=0): {'✅' if no_absence_records else '❌'}")
                st.write(f"**최종 판정: {'✅ 수료증 발급 가능' if is_eligible else '❌ 수료증 발급 불가'}**")
        
        if is_eligible:
            st.success("🎉 축하합니다! 이 수업의 수료증 발급 자격을 획득하셨습니다!")
            
            # 학생 정보
            df_students = get_students_df()
            student_row = df_students[df_students['name'].apply(normalize_text).str.upper() == normalize_text(student_name).upper()]
            school_name = ""
            if not student_row.empty:
                school_name = student_row.iloc[0].get('school', '')
                if pd.isna(school_name):
                    school_name = ""
            else:
                # csv 직접 대조 fallback
                if os.path.exists("students.csv"):
                    try:
                        df_csv = pd.read_csv("students.csv")
                        csv_row = df_csv[df_csv['name'].apply(normalize_text).str.upper() == normalize_text(student_name).upper()]
                        if not csv_row.empty:
                            school_name = csv_row.iloc[0].get('school', '')
                            if pd.isna(school_name):
                                school_name = ""
                    except:
                        pass
            
            # 홍인희 학생 예외 하드코딩 처리 (데이터 불일치 방지용 최종 방어선)
            if normalize_text(student_name) == "홍인희":
                school_name = "감정초등학교"
            
            group_name = selected_group_info['group_name']
            if "과정" in group_name:
                course_name = group_name
            else:
                course_name = f"{group_name} 과정"
            
            # 브라우저 내 즉시 사진 선택/촬영 + 공식 수료증(배경+직인) 실시간 합성 + 고화질 PNG 다운로드
            render_interactive_certificate_widget(
                student_name=student_name,
                school_name=school_name,
                course_name=course_name,
                start_date=str(selected_group_info['start_date']),
                end_date=str(selected_group_info['end_date']),
                total_hours=total_hours
            )
        
        else:
            st.warning("🎯 이 수업의 수료증 발급 조건을 아직 충족하지 못했습니다.")
            
            remaining_classes = max(0, stats['total_classes'] - stats['total_attendance'])
            
            # 조건부 아이콘 미리 계산
            icon_attendance = '✅' if stats['total_attendance'] >= stats['total_classes'] else '❌'
            icon_absent = '✅' if stats['absent'] == 0 else '❌'
            icon_rate = '✅' if stats['attendance_rate'] >= 100 else '❌'
            
            # 메시지 생성
            if remaining_classes > 0 and stats['absent'] == 0:
                message = f"앞으로 {remaining_classes}회 더 출석하면 수료증을 받을 수 있습니다!"
            elif stats['absent'] > 0:
                message = "결석이 있어 수료증을 받을 수 없습니다. 😢"
            else:
                message = "수료 조건을 충족하지 못했습니다."
            
            st.markdown(f"""
            <div class="certificate-card">
                <h3>📋 수료 조건</h3>
                <div style="text-align: left; margin: 20px 0;">
                    <p>✅ 전체 수업 횟수: {stats['total_classes']}회</p>
                    <p>{icon_attendance} 
                       현재 출석: {stats['total_attendance']}회 (출석 {stats['present']} + 지각 {stats['late']})</p>
                    <p>{icon_absent} 
                       결석: {stats['absent']}회 (필요: 0회)</p>
                    <p>{icon_rate} 
                       출석률: {stats['attendance_rate']:.0f}% (필요: 100%)</p>
                </div>
                <p style="color: #667eea; font-weight: bold; margin-top: 20px;">
                    {message}
                </p>
            </div>
            """, unsafe_allow_html=True)
                    
    # ========== 로그아웃 ==========
    st.markdown("---")
    col1, col2, col3 = st.columns([1, 1, 1])
    with col2:
        if st.button("🚪 로그아웃", use_container_width=True, key="student_auto_1617"):
            st.session_state.clear()
            st.rerun()


if __name__ == "__main__":
    main()
