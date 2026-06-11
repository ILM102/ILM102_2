import xml.etree.ElementTree as ET
import pandas as pd
import requests
import streamlit as st
import pydeck as pdk
import re

# Streamlit 기본 페이지 설정
st.set_page_config(page_title="로컬 맛집 추천 프로그램", layout="centered")

# --- [다국어 고정 UI 텍스트 사전 정의] ---
LANG_DICT = {
    "ko": {
        "title": "로컬 맛집 추천 프로그램",
        "api_label": "OPEN API 인증키를 입력하세요.",
        "sido_label": "시/도를 선택하세요.",
        "sigungu_label": "시/군/구를 선택하세요.",
        "category_label": "음식 분류를 선택하세요.",
        "result_title": "선택된 지역 및 업종 맛집 목록 (총 {}곳, 점수 순 정렬)",
        "map_title": "선택된 식당 위치 및 상호명 지도",
        "no_data": "해당 구역 내에 수집된 음식점 데이터가 없습니다.",
        "col_name": "상호명",
        "col_cat": "음식분류",
        "col_score": "맛집점수",
        "col_addr": "주소"
    },
    "en": {
        "title": "Local Restaurant Recommendation Program",
        "api_label": "Enter OPEN API Authentication Key.",
        "sido_label": "Select City/Province (Sido).",
        "sigungu_label": "Select District (Sigungu).",
        "category_label": "Select Food Category.",
        "result_title": "Recommended Restaurants in Selected Area & Category (Total: {}, Sorted by Score)",
        "map_title": "Map of Selected Restaurants and Names",
        "no_data": "No restaurant data collected in this area.",
        "col_name": "Name",
        "col_cat": "Category",
        "col_score": "Score",
        "col_addr": "Address"
    }
}

# --- [시스템 세션 상태 및 언어 전환 버튼 초기화] ---
if "lang" not in st.session_state:
    st.session_state.lang = "ko"  # 기본값: 한국어

# 우측 상단 배치를 위한 레이아웃 분할
col_space, col_ko, col_en = st.columns([7.6, 1.2, 1.2])
with col_ko:
    if st.button("한국어", use_container_width=True):
        st.session_state.lang = "ko"
        st.rerun()  # 화면 즉시 새로고침
with col_en:
    if st.button("영어", use_container_width=True):
        st.session_state.lang = "en"
        st.rerun()  # 화면 즉시 새로고침

# 현재 선택된 언어셋 바인딩
t = LANG_DICT[st.session_state.lang]

# 프로그램 메인 제목 출력
st.title(t["title"])


@st.cache_data(show_spinner=False)
def translate_text(text, target_lang):
    """한국어 텍스트 데이터를 구글 번역기를 통해 실시간 번역 및 캐싱하는 함수"""
    if not text or target_lang == "ko":
        return text
    try:
        from deep_translator import GoogleTranslator
        return GoogleTranslator(source='ko', target=target_lang).translate(text)
    except Exception:
        return text  # 번역 실패 시 원본 한국어 반환


@st.cache_data(show_spinner=False)
def fetch_sido_list(auth_key):
    """주소에 인증키를 직접 결합하여 전국 시/도 목록을 가져오는 함수"""
    clean_key = auth_key.strip()
    url = f"https://apis.data.go.kr/B553077/api/open/sdsc2/baroApi?resId=dong&catId=mega&type=xml&serviceKey={clean_key}"

    try:
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return {}

        root = ET.fromstring(response.text)
        sido_dict = {}
        for item in root.findall(".//item"):
            cd = item.find("ctprvnCd")
            nm = item.find("ctprvnNm")
            if cd is not None and nm is not None:
                sido_dict[nm.text] = cd.text
        return dict(sorted(sido_dict.items()))
    except Exception:
        return {}


@st.cache_data(show_spinner=False)
def fetch_sigungu_list(auth_key, sido_code):
    """주소에 인증키를 직접 결합하여 선택된 시/도 하위의 시/군/구 목록을 가져오는 함수"""
    clean_key = auth_key.strip()
    url = f"https://apis.data.go.kr/B553077/api/open/sdsc2/baroApi?resId=dong&catId=cty&ctprvnCd={sido_code}&type=xml&serviceKey={clean_key}"

    try:
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return {}

        root = ET.fromstring(response.text)
        sigungu_dict = {}
        for item in root.findall(".//item"):
            cd = item.find("signguCd")
            nm = item.find("signguNm")
            if cd is not None and nm is not None:
                sigungu_dict[nm.text] = cd.text
        return dict(sorted(sigungu_dict.items()))
    except Exception:
        return {}


def calculate_restaurant_score(item, total_items):
    """정규식 패턴과 지정된 규칙을 적용하여 맛집 점수를 계산하는 함수"""
    score = 50  # 기본 점수 50점

    bizes_nm = item.findtext("bizesNm", default="")
    trdar_nm = item.findtext("trdarNm", default="")
    lcls_cd = item.findtext("indsLclsCd", default="")
    mcls_cd = item.findtext("indsMclsCd", default="")
    scls_cd = item.findtext("indsSclsCd", default="")
    adong_nm = item.findtext("adongNm", default="")

    # 1. 프랜차이즈 단어 패턴 매칭 (오탐 방지 정밀 매칭 적용)
    is_franchise = False
    if re.search(r'\d+호점|(?<!전문)점$|직영점|체인점|가맹점|\(.*점\)', bizes_nm):
        is_franchise = True

    franchise_brands = ["이디야", "스타벅스", "투썸", "파리바게뜨", "뚜레쥬르", "맥도날드", "롯데리아", "버거킹", "비비큐", "BHC", "교촌", "굽네"]
    if any(brand in bizes_nm for brand in franchise_brands):
        is_franchise = True

    if is_franchise:
        score -= 50

    # 2. 상권 등 인구가 많은 지역에 위치하면 +20점
    if trdar_nm and len(trdar_nm.strip()) > 0:
        score += 20

    # 3. 해당 행정동 내에서 경쟁 업체 수가 많은 상권(음식점 밀집도 10개 이상)에 있으면 +20점
    same_dong_count = sum(1 for x in total_items if x.findtext("adongNm", default="") == adong_nm)
    if same_dong_count >= 10:
        score += 20

    # 4. 대분류-중분류-소분류가 명확히 전문점 스타일로 일치하면 +20점
    if lcls_cd and mcls_cd and scls_cd:
        if mcls_cd.startswith(lcls_cd) and scls_cd.startswith(mcls_cd[:4]):
            score += 20

    return score


def fetch_and_filter_restaurants_method_a(auth_key, signgu_code):
    """소상공인 API 호출 및 데이터 가공을 수행하는 함수"""
    clean_key = auth_key.strip()
    url = f"https://apis.data.go.kr/B553077/api/open/sdsc2/storeListInDong?divId=signguCd&key={signgu_code}&indsLclsCd=I2&numOfRows=3000&type=xml&serviceKey={clean_key}"

    try:
        response = requests.get(url, timeout=15)
        response.raise_for_status()
        xml_data = response.text

        if (
                "INVALID_KEY" in xml_data
                or "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR" in xml_data
        ):
            return {"success": False, "msg": "인증키가 올바르지 않거나 유효하지 않습니다."}

        root = ET.fromstring(xml_data)

        result_code = root.find(".//resultCode")
        if result_code is not None and result_code.text != "00":
            result_msg = root.find(".//resultMsg")
            msg = (
                result_msg.text
                if result_msg is not None
                else "데이터를 불러오지 못했습니다."
            )
            return {"success": False, "msg": msg}

        restaurant_list = []
        all_items = root.findall(".//item")

        for item in all_items:
            bizes_nm = item.find("bizesNm")
            inds_scls_nm = item.find("indsSclsNm")
            lno_adr = item.find("lnoAdr")
            lat = item.find("lat")
            lon = item.find("lon")

            if lat is not None and lon is not None:
                calculated_score = calculate_restaurant_score(item, all_items)

                restaurant_list.append(
                    {
                        "상호명": bizes_nm.text if bizes_nm is not None else "",
                        "음식분류": (
                            inds_scls_nm.text if inds_scls_nm is not None else ""
                        ),
                        "맛집점수": calculated_score,
                        "주소": lno_adr.text if lno_adr is not None else "",
                        "latitude": float(lat.text),
                        "longitude": float(lon.text)
                    }
                )

        return {"success": True, "data": restaurant_list}

    except requests.exceptions.RequestException:
        return {"success": False, "msg": "네트워크 연결 또는 API 서버 오류가 발생했습니다."}
    except ET.ParseError:
        return {"success": False, "msg": "올바르지 않은 XML 데이터 형식입니다."}


# 1. 인증키 입력 창
auth_key_input = st.text_input(t["api_label"], type="password")

if auth_key_input:
    sido_map = fetch_sido_list(auth_key_input)

    if sido_map:
        # [지역 번역 구현] 한국어 키값을 번역하여 셀렉트박스에 노출하되, 내부 API 코드값은 정상 유지
        display_sido_map = {translate_text(k, st.session_state.lang): v for k, v in sido_map.items()}
        selected_sido_display = st.selectbox(t["sido_label"], list(display_sido_map.keys()))
        sido_code = display_sido_map[selected_sido_display]

        sigungu_map = fetch_sigungu_list(auth_key_input, sido_code)

        if sigungu_map:
            # [구 명칭 번역 구현] 구 이름을 영어/한국어로 변환하여 노출
            display_sigungu_map = {translate_text(k, st.session_state.lang): v for k, v in sigungu_map.items()}
            selected_sigungu_display = st.selectbox(t["sigungu_label"], list(display_sigungu_map.keys()))
            sigungu_code = display_sigungu_map[selected_sigungu_display]

            result = fetch_and_filter_restaurants_method_a(auth_key_input, sigungu_code)

            if result["success"]:
                raw_data = result["data"]

                if raw_data:
                    df_raw = pd.DataFrame(raw_data)
                    food_categories = sorted(list(df_raw["음식분류"].unique()))

                    # [업종명 번역 구현] 셀렉트박스에는 번역본을 보여주고 내부 필터링은 원본 한국어와 매핑되도록 처리
                    category_mapping = {translate_text(cat, st.session_state.lang): cat for cat in food_categories}
                    selected_category_display = st.selectbox(t["category_label"], list(category_mapping.keys()))
                    selected_category_ko = category_mapping[selected_category_display]

                    df_filtered = df_raw[df_raw["음식분류"] == selected_category_ko]
                    df_sorted = df_filtered.sort_values(by="맛집점수", ascending=False)

                    st.write(t["result_title"].format(len(df_sorted)))

                    if not df_sorted.empty:
                        # [식당 정보 알맹이 번역 구현] 화면에 최종 출력될 행들에 대해서만 실시간 데이터 번역 적용
                        df_sorted["상호명_display"] = df_sorted["상호명"].apply(
                            lambda x: translate_text(x, st.session_state.lang))
                        df_sorted["음식분류_display"] = df_sorted["음식분류"].apply(
                            lambda x: translate_text(x, st.session_state.lang))
                        df_sorted["주소_display"] = df_sorted["주소"].apply(
                            lambda x: translate_text(x, st.session_state.lang))

                        # 표(데이터프레임) 헤더 및 알맹이 번역본 매핑 출력
                        df_display = df_sorted[["상호명_display", "음식분류_display", "맛집점수", "주소_display"]].rename(
                            columns={
                                "상호명_display": t["col_name"],
                                "음식분류_display": t["col_cat"],
                                "맛집점수": t["col_score"],
                                "주소_display": t["col_addr"]
                            }
                        )
                        st.dataframe(df_display, use_container_width=True)

                        # 2. 지도 시각화 레이아웃 (번역된 상호명 및 주소 정보 연동)
                        st.write(t["map_title"])

                        mid_lat = df_sorted["latitude"].mean()
                        mid_lon = df_sorted["longitude"].mean()

                        scatterplot_layer = pdk.Layer(
                            "ScatterplotLayer",
                            data=df_sorted,
                            get_position="[longitude, latitude]",
                            get_color="[255, 50, 50, 180]",
                            get_radius=25,
                            pickable=True,
                        )

                        # 지도 상단 글자 레이어에 번역 완료된 상호명 컬럼(`상호명_display`) 매핑
                        text_layer = pdk.Layer(
                            "TextLayer",
                            data=df_sorted,
                            get_position="[longitude, latitude]",
                            get_text="상호명_display",
                            get_size=14,
                            get_color="[30, 30, 30, 255]",
                            get_alignment_baseline="'bottom'",
                            get_text_anchor="'middle'",
                            font_family="'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif"
                        )

                        # 지도 마우스 팝업 툴팁에도 번역본 반영
                        st.pydeck_chart(pdk.Deck(
                            layers=[scatterplot_layer, text_layer],
                            initial_view_state=pdk.ViewState(
                                latitude=mid_lat,
                                longitude=mid_lon,
                                zoom=14.5,
                                pitch=0,
                            ),
                            tooltip={
                                "html": f"<b>{{상호명_display}}</b><br/>{t['col_score']}: {{맛집점수}}<br/>{t['col_addr']}: {{주소_display}}",
                                "style": {"backgroundColor": "maroon", "color": "white"}
                            }
                        ))
                else:
                    st.info(t["no_data"])
            else:
                st.error(result["msg"])
        else:
            st.warning("시/군/구 목록을 불러오지 못했습니다.")
    else:
        st.error(
            "시/도 목록을 불러오지 못했습니다. 인증키를 다시 확인해 주세요."
        )