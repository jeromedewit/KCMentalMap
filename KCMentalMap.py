# KCMentalMap.py
# Interactive atlas of Korean-language songs from the Korean-Chinese (Joseonjok) tradition
from itertools import combinations, product

import pandas as pd
import streamlit as st
import folium
from folium.plugins import MarkerCluster, HeatMap
from streamlit_folium import st_folium
import networkx as nx
from pyvis.network import Network
import plotly.express as px
from pathlib import Path

st.set_page_config(page_title="Mental Map of Korean-Chinese Songs | 조선족 노래 지도", layout="wide")

st.markdown("""
<style>
    /* Main page background and text */
    .stApp {
        background-color: #f8f7f3;
        color: #263238;
    }

    /* Sidebar */
    [data-testid="stSidebar"] {
        background-color: #e9f0ed;
    }

    /* Main title */
    h1 {
        color: #244f46;
    }

    /* Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }

    .stTabs [data-baseweb="tab"] {
        background-color: #edf2ef;
        border-radius: 8px 8px 0 0;
        padding: 8px 16px;
    }

    /* Give the main content some breathing room */
    .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1400px;
    }
</style>
""", unsafe_allow_html=True)

SEP = "|"

# ----------------------------------------------------------------------------
# 1. DATA LOADING
# ----------------------------------------------------------------------------
def split_multi(series: pd.Series) -> pd.Series:
    return (series.fillna("")
                  .astype(str)
                  .apply(lambda s: [x.strip() for x in s.split(SEP) if x.strip()]))

def explode_col(df: pd.DataFrame, col: str, newname: str) -> pd.DataFrame:
    out = df.copy()
    out[newname] = split_multi(out[col])
    return out.explode(newname).dropna(subset=[newname])

def youtube_embed(url: str) -> str | None:
    if not isinstance(url, str) or "youtu" not in url:
        return None
    vid = url.split("v=")[-1].split("&")[0] if "v=" in url else url.rstrip("/").split("/")[-1]
    return f"https://www.youtube.com/embed/{vid}"

# ----------------------------------------------------------------------------
# 2. SIDEBAR: UPLOAD + FILTERS
# ----------------------------------------------------------------------------
# Load the project's fixed datasets, regardless of where the app is launched.
data_dir = Path(__file__).resolve().parent / "data"

songs = pd.read_csv(data_dir / "songs.csv", encoding="utf-8-sig")
locs = pd.read_csv(data_dir / "locations.csv", encoding="utf-8-sig")

st.sidebar.header("🎵 Filter Songs / 필터")

# normalise expected columns
for c in ["locations", "themes", "lyrics_ko", "youtube_url", "artist", "author", "composer", "title_ko"]:
    if c not in songs.columns:
        songs[c] = ""
    else:
        # Replace missing cells with empty strings, and ensure text values
        songs[c] = songs[c].fillna("").astype(str)
        
songs["year"] = pd.to_numeric(songs.get("year"), errors="coerce")
songs["decade"] = (songs["year"] // 10 * 10).astype("Int64")

yr_min, yr_max = int(songs["year"].min(skipna=True)), int(songs["year"].max(skipna=True))
yr = st.sidebar.slider("Year / 발표 연도", yr_min, yr_max, (yr_min, yr_max))

all_themes = sorted({t for lst in split_multi(songs["themes"]) for t in lst})
all_places = sorted({p for lst in split_multi(songs["locations"]) for p in lst})
all_artists = sorted(songs["artist"].dropna().astype(str).unique())
all_authors = sorted(songs["author"].dropna().astype(str).unique())
all_composers = sorted(songs["composer"].dropna().astype(str).unique())

f_themes  = st.sidebar.multiselect("Themes / 주제", all_themes)
f_places  = st.sidebar.multiselect("Places / 장소", all_places)
f_artists = st.sidebar.multiselect("Artist / 가수", all_artists)
f_authors = st.sidebar.multiselect("Author / 작사", all_authors)
f_composers = st.sidebar.multiselect("Composer / 작곡가", all_composers)
f_text    = st.sidebar.text_input("Search Lyrics & Titles / 가사·제목 검색")
only_yt   = st.sidebar.checkbox("Only with Links to Youtube / 유튜브 링크 있는 곡만")

mask = songs["year"].between(*yr) | songs["year"].isna()
if f_themes:
    mask &= split_multi(songs["themes"]).apply(lambda L: bool(set(L) & set(f_themes)))
if f_places:
    mask &= split_multi(songs["locations"]).apply(lambda L: bool(set(L) & set(f_places)))
if f_artists:
    mask &= songs["artist"].isin(f_artists)
if f_authors:
    mask &= songs["author"].isin(f_authors)
if f_composers:
    mask &= songs["composer"].isin(f_composers)
if f_text:
    hay = songs[["title_ko", "lyrics_ko"]].astype(str).agg(" ".join, axis=1)
    mask &= hay.str.contains(f_text, case=False, na=False)
if only_yt:
    mask &= songs["youtube_url"].astype(str).str.contains("youtu", na=False)

sel = songs[mask].copy()
st.sidebar.metric("Selected Songs / 선택된 곡", f"{len(sel)} / {len(songs)}")
st.sidebar.download_button("⬇️ Download Selection to CSV", sel.to_csv(index=False).encode("utf-8-sig"),
                           "filtered_songs.csv", "text/csv")

# ----------------------------------------------------------------------------
# 3. MAIN LAYOUT
# ----------------------------------------------------------------------------
st.title("🎵 Mental Map of Korean-Chinese Songs · 조선족 노래 지도")

st.markdown(
    "Explore the places, themes, and histories found in Korean-language "
    "songs from the Korean-Chinese community (Choseonjok). Use the filters in the sidebar "
    "to create your own map and network."
)

st.divider()

tab_map, tab_net, tab_time, tab_song, tab_data = st.tabs(
    ["🗺️ Map 지도", "🕸️ Network 네트워크", "📈 Timeline 시대", "🎤 Song 곡 보기", "📄 Dataset 데이터"])

# long format: one row per (song, place)
sp = explode_col(sel, "locations", "place").merge(
        locs, left_on="place", right_on="location_name", how="left")

# ---------------------------- MAP -------------------------------------------
with tab_map:
    c1, c2, c3 = st.columns(3)
    basemap = c1.selectbox("Basemap / 배경지도",
                           ["OpenStreetMap", "Esri.NatGeoWorldMap", "Stadia.AlidadeSmoothDark", "TopPlusOpen.Color"])
    mode = c2.radio("Display / 표시", ["Markers + clusters", "Heatmap", "Song routes"],
                    horizontal=False)
    scale = c3.slider("Marker Scale / 마커 크기", 1, 10, 4)

    geo = sp.dropna(subset=["lat", "lon"])
    if geo.empty:
        st.warning("No coordinates found / 좌표가 없습니다")
    else:
        m = folium.Map(location=[geo["lat"].mean(), geo["lon"].mean()],
                       zoom_start=5, tiles=basemap)

        if mode == "Heatmap":
            HeatMap(geo[["lat", "lon"]].values.tolist(), radius=25).add_to(m)
        elif mode == "Song routes":
            # draw a line linking the places mentioned within the same song
            for sid, g in geo.groupby("song_id"):
                pts = g[["lat", "lon"]].values.tolist()
                if len(pts) > 1:
                    folium.PolyLine(pts, weight=2, opacity=.6,
                                    tooltip=g["title_ko"].iloc[0]).add_to(m)
            for _, r in geo.iterrows():
                folium.CircleMarker([r.lat, r.lon], radius=4, fill=True,
                                    tooltip=r["place"]).add_to(m)
        else:
            cluster = MarkerCluster().add_to(m)
            for place, g in geo.groupby("place"):
                r0 = g.iloc[0]
                items = []
                for _, r in g.iterrows():
                    yt = f" · <a href='{r.youtube_url}' target='_blank'>▶ YouTube</a>" \
                         if isinstance(r.youtube_url, str) and "youtu" in r.youtube_url else ""
                    yr_ = "" if pd.isna(r.year) else f" ({int(r.year)})"
                    items.append(f"<li>{r.title_ko}{yr_} — {r.artist}{yt}</li>")
                html = (f"<b>{place}</b> / {r0.get('name_zh','')} "
                        f"({r0.get('name_en','')})<br><i>{len(g)} songs</i>"
                        f"<ul style='padding-left:16px'>{''.join(items)}</ul>")
                folium.CircleMarker(
                    [r0.lat, r0.lon], radius=scale + len(g) * scale * 0.6,
                    color="#c0392b", fill=True, fill_opacity=.6,
                    tooltip=f"{place} ({len(g)})",
                    popup=folium.Popup(html, max_width=380)).add_to(cluster)

        st_folium(m, width='stretch', height=620, returned_objects=[])

    st.subheader("Most-sung places / 가장 많이 불린 장소")
    st.plotly_chart(px.bar(sp["place"].value_counts().head(20)[::-1],
                           orientation="h", labels={"value": "songs", "index": "place"}),
                    width='stretch')

# -------------------------- NETWORK -----------------------------------------
with tab_net:
    kind = st.selectbox("Network Type / 네트워크 유형", [
        "Place ↔ Place / 장소 ↔ 장소 (co-occurrence in a song)",
        "Place ↔ Theme / 장소 ↔ 주제",
        "Theme ↔ Theme / 주제 ↔ 주제 (theme co-occurrence)",
        "Song ↔ Place / 곡 ↔ 장소 (bipartite song–place)",
    ])
    min_w = st.slider("Min Edge Weight / 최소 간선 가중치", 1, 5, 1)
    physics = st.checkbox("Physics / 물리 시뮬레이션", True)

    G = nx.Graph()
    def add(u, v, cu, cv):
        G.add_node(u, group=cu); G.add_node(v, group=cv)
        G.add_edge(u, v, weight=G.get_edge_data(u, v, {}).get("weight", 0) + 1)

    pl = split_multi(sel["locations"]); th = split_multi(sel["themes"])
    for (_, row), P, T in zip(sel.iterrows(), pl, th):
        if kind.startswith("Place ↔ Place / 장소 ↔ 장소"):
            for a, b in combinations(sorted(set(P)), 2): add(a, b, "place", "place")
        elif kind.startswith("Place ↔ Theme / 장소 ↔ 주제"):
            for a, b in product(set(P), set(T)): add(a, b, "place", "theme")
        elif kind.startswith("Theme ↔ Theme / 주제 ↔ 주제"):
            for a, b in combinations(sorted(set(T)), 2): add(a, b, "theme", "theme")
        else:
            for a in set(P): add(str(row["title_ko"]), a, "song", "place")

    G.remove_edges_from([(u, v) for u, v, d in G.edges(data=True) if d["weight"] < min_w])
    G.remove_nodes_from(list(nx.isolates(G)))

    if G.number_of_nodes() == 0:
        st.info("No edges for these filters / 조건에 맞는 간선이 없습니다")
    else:
        colors = {"place": "#e74c3c", "theme": "#2980b9", "song": "#27ae60"}
        net = Network(height="650px", width="100%", bgcolor="#ffffff",
                      font_color="#222", cdn_resources="in_line")
        net.toggle_physics(physics)
        for n, d in G.nodes(data=True):
            net.add_node(n, label=n, color=colors.get(d.get("group"), "#888"),
                         size=10 + 4 * G.degree(n), title=f"{n} (degree {G.degree(n)})")
        for u, v, d in G.edges(data=True):
            net.add_edge(u, v, value=d["weight"], title=f"co-occurrence: {d['weight']}")
        st.iframe(net.generate_html(notebook=False), height=680)

        cA, cB = st.columns(2)
        cA.metric("Nodes", G.number_of_nodes()); cB.metric("Edges", G.number_of_edges())
        cent = pd.Series(nx.degree_centrality(G)).sort_values(ascending=False).head(15)
        cA.dataframe(cent.rename("degree centrality"))
        # export for Gephi
        import io; buf = io.BytesIO()
        nx.write_gexf(G, buf); 
        cB.download_button("⬇️ GEXF (Gephi)", buf.getvalue(), "network.gexf")

# -------------------------- TIMELINE ----------------------------------------
with tab_time:
    c1, c2 = st.columns(2)
    per_dec = sel.dropna(subset=["decade"]).groupby("decade").size().reset_index(name="songs")
    c1.plotly_chart(px.bar(per_dec, x="decade", y="songs", title="Songs per Decade / 곡 수"),
                    width='stretch')

    th_dec = (explode_col(sel.dropna(subset=["decade"]), "themes", "theme")
              .groupby(["decade", "theme"]).size().reset_index(name="n"))
    c2.plotly_chart(px.bar(th_dec, x="decade", y="n", color="theme",
                           title="Themes by Decade / 시대별 주제"), width='stretch')

    pl_dec = (explode_col(sel.dropna(subset=["decade"]), "locations", "place")
              .groupby(["decade", "place"]).size().reset_index(name="n"))
    st.plotly_chart(px.density_heatmap(pl_dec, x="decade", y="place", z="n",
                                       title="Place ↔ Timeline Heatmap / 장소 × 시대 히트맵"), width='stretch')

# --------------------------- SONG VIEW --------------------------------------
with tab_song:
    if len(sel) == 0:
        st.info("No songs for these filters / 필터 조건에 맞는 곡이 없습니다.")
    else:
        label = sel.apply(lambda r: f"{r['title_ko']} — {r['artist']} "
                                    f"({'' if pd.isna(r['year']) else int(r['year'])})", axis=1)
        pick = st.selectbox("Choose a Song / 곡 선택", label)
        row = sel[label == pick].iloc[0]

        left, right = st.columns([1, 1])
        with left:
            st.subheader(row["title_ko"])
            st.caption(f"{row.get('artist')} · {row.get('year','')}")
            emb = youtube_embed(row["youtube_url"])
            if emb:
                st.iframe(emb, height=315)
            else:
                st.info("No Youtube Link / 유튜브 링크 없음")
            st.markdown(f"**Place / 장소**: {row['locations'].replace(SEP, ', ')}")
            st.markdown(f"**Theme / 주제**: {row['themes'].replace(SEP, ', ')}")

            # mini-map of this song only
            g = locs[locs["location_name"].isin(row["locations"].split(SEP))].dropna(subset=["lat"])
            if not g.empty:
                mm = folium.Map(location=[g.lat.mean(), g.lon.mean()], zoom_start=5,
                                tiles="Esri.NatGeoWorldMap")
                for _, r in g.iterrows():
                    folium.Marker([r.lat, r.lon], tooltip=r.location_name).add_to(mm)
                st_folium(mm, height=300, width='stretch', returned_objects=[])
        with right:
            st.subheader("Song Lyrics / 가사")
            txt = str(row.get("lyrics_ko", ""))
            if f_text:
                txt = txt.replace(f_text, f"**:red[{f_text}]**")
            st.markdown(txt.replace("\n", "  \n"))

# ----------------------------- DATA -----------------------------------------
with tab_data:
    st.dataframe(sel, width='stretch', height=500)
    st.caption("Gazetteer of Places")
    st.dataframe(locs, width='stretch')

# ----------------------------- LOGOS ----------------------------------------
# Footer
st.divider()

assets_dir = Path(__file__).resolve().parent / "assets"
logo1, logo2, logo3 = st.columns(3)

with logo1:
    with st.container(horizontal_alignment="center"):
        st.image(str(assets_dir / "UniWien_logo.png"), width=300)

with logo2:
    with st.container(horizontal_alignment="center"):
        st.image(str(assets_dir / "Ostasien_logo.png"), width=150)

with logo3:
    with st.container(horizontal_alignment="center"):
        st.image(str(assets_dir / "AKS_logo.png"), width=300)

st.divider()
st.caption("© 2026 Jerôme De Wit. All rights reserved.")
