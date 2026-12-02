import streamlit as st
import requests
from bs4 import BeautifulSoup
import pdfplumber
import pandas as pd
import io
import re

# --- CONFIGURATION ---
BASE_URL = "https://www.thenrai.in/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Years available on the NRAI site
AVAILABLE_YEARS = [str(year) for year in range(2015, 2027)]

st.set_page_config(page_title="NRAI Results Scraper", layout="wide")

# --- SCRAPING FUNCTIONS (Pure Requests) ---

@st.cache_data(show_spinner=False)
def get_competition_links(year):
    """Fetches competitions for a specific year using pure requests (bypassing ASP.NET postback)."""
    session = requests.Session()
    session.headers.update(HEADERS)
    
    try:
        # 1. Get the initial page to extract hidden ASP.NET tokens
        initial_response = session.get(f"{BASE_URL}results.aspx", timeout=15)
        initial_response.raise_for_status()
        soup = BeautifulSoup(initial_response.content, "html.parser")
        
        # 2. Extract the hidden tokens required for form submission
        viewstate = soup.find("input", {"name": "__VIEWSTATE"})["value"]
        eventvalidation = soup.find("input", {"name": "__EVENTVALIDATION"})["value"]
        
        # 3. Find the exact name of the year dropdown
        # (Usually it's something like 'ctl00$ContentPlaceHolder1$ddlYear')
        select_tag = soup.find("select", id=re.compile(r"ddlYear|DropDownList1", re.I))
        if not select_tag:
            st.error("Could not find the Year dropdown on the NRAI site. The layout may have changed.")
            return []
        select_name = select_tag["name"]
        
        # 4. Prepare the POST payload
        payload = {
            "__EVENTTARGET": select_name, # Triggers the dropdown change event
            "__EVENTARGUMENT": "",
            "__VIEWSTATE": viewstate,
            "__EVENTVALIDATION": eventvalidation,
            select_name: year # The selected year
        }
        
        # 5. Send the POST request
        response = session.post(f"{BASE_URL}results.aspx", data=payload, timeout=15)
        response.raise_for_status()
        
        # 6. Parse the new page content
        new_soup = BeautifulSoup(response.content, "html.parser")
        competitions = []
        
        for a_tag in new_soup.find_all('a', href=True):
            if 'details.aspx?view=' in a_tag['href']:
                full_url = f"{BASE_URL}{a_tag['href']}"
                text = a_tag.text.strip()
                clean_text = re.sub(r'^\d+\.\s*', '', text)
                competitions.append({"title": clean_text, "url": full_url})
                
        return competitions
        
    except Exception as e:
        st.error(f"Error fetching competitions for {year}: {e}")
        return []

def get_pdf_links(competition_url):
    """Goes to the competition detail page and extracts PDF links with their categories."""
    try:
        response = requests.get(competition_url, headers=HEADERS, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, "html.parser")
        
        pdf_links = []
        for a_tag in soup.find_all('a', href=True):
            if '.pdf' in a_tag['href'].lower():
                href = a_tag['href']
                if href.startswith('/'):
                    full_pdf_url = f"https://www.thenrai.in{href}"
                elif href.startswith('http'):
                    full_pdf_url = href
                else:
                    full_pdf_url = f"https://www.thenrai.in/{href}"
                
                category_name = a_tag.text.strip()
                if not category_name:
                    category_name = f"Event PDF - {len(pdf_links) + 1}"
                    
                pdf_links.append({"name": category_name, "url": full_pdf_url})
        return pdf_links
    except Exception as e:
        st.error(f"Error fetching PDF links: {e}")
        return []

def download_pdf(url):
    """Downloads a PDF into memory."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=30)
        response.raise_for_status()
        return io.BytesIO(response.content)
    except Exception as e:
        st.error(f"Error downloading PDF: {e}")
        return None

# --- DATA PARSING FUNCTIONS ---

def parse_athlete_info(raw_name_text):
    """
    Parses the complex NRAI name format.
    Example input: "46 4902 SURYANSH NARAYAN\n(SHM1908201101)"
    Or: "45 460 SUKHMANPREET SINGH\nBAJWA"
    """
    if not raw_name_text:
        return "", ""
        
    text = str(raw_name_text).replace('\n', ' ').strip()
    
    # Try to find the Shooter ID (e.g., SHM..., HSM..., etc. in brackets)
    shooter_id = ""
    id_match = re.search(r'\(([A-Z]{3}\d+)\)', text)
    if id_match:
        shooter_id = id_match.group(1)
        # Remove the ID from the name string for cleaner display
        text = re.sub(r'\([A-Z]{3}\d+\)', '', text).strip()
        
    # Sometimes there are leading numbers (SrNo and CompNo) merged into the name cell
    # We use regex to remove leading digits and spaces
    name = re.sub(r'^[\d\s]+', '', text).strip()
    
    return name, shooter_id

def extract_tables_from_pdf(pdf_bytes, search_query=None):
    """
    Parses the PDF and extracts tables. 
    If search_query is provided, it filters rows where the query matches 
    Name, Comp No, Shooter ID, or State.
    """
    all_extracted_data = []
    
    with pdfplumber.open(pdf_bytes) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            tables = page.extract_tables()
            
            for table in tables:
                if not table or len(table) < 2:
                    continue
                    
                # Extract and clean headers
                raw_headers = table[0]
                headers = []
                for h in raw_headers:
                    if h is None:
                        headers.append("Unnamed")
                    else:
                        headers.append(str(h).replace('\n', ' ').strip())
                
                # Make headers unique
                unique_headers = []
                for i, h in enumerate(headers):
                    if h in unique_headers:
                        unique_headers.append(f"{h}_{i}")
                    else:
                        unique_headers.append(h)
                
                for row in table[1:]:
                    if not any(row): continue
                    
                    row_dict = dict(zip(unique_headers, row))
                    row_dict['Page'] = page_num
                    
                    # --- NRAI Specific Cleaning ---
                    name_col_key = 'Athlete Name' if 'Athlete Name' in row_dict else unique_headers[2]
                    raw_name = row_dict.get(name_col_key, "")
                    
                    clean_name, shooter_id = parse_athlete_info(raw_name)
                    
                    row_dict['Clean Athlete Name'] = clean_name
                    row_dict['Shooter ID'] = shooter_id
                    
                    # Filter Logic
                    if search_query:
                        query = str(search_query).lower()
                        match = False
                        
                        # Search across multiple fields
                        searchable_fields = [
                            str(row_dict.get('Clean Athlete Name', '')).lower(),
                            str(row_dict.get('Comp No.', '')).lower(),
                            str(row_dict.get('Shooter ID', '')).lower(),
                            str(row_dict.get('State', '')).lower()
                        ]
                        
                        for field in searchable_fields:
                            if query in field:
                                match = True
                                break
                                
                        if match:
                            all_extracted_data.append(row_dict)
                    else:
                        all_extracted_data.append(row_dict)
                        
    return pd.DataFrame(all_extracted_data)

# --- UI LAYOUT ---

st.title("🎯 NRAI Results Extractor")
st.markdown("Fetch and analyze shooting competition results directly from the NRAI website.")

tab1, tab2 = st.tabs(["📊 View Competition Results", "🔍 Search Shooter"])

with tab1:
    st.header("View Competition Results")
    st.write("Select a Year, Competition, and Event Category to view the results.")
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        selected_year = st.selectbox("1. Select Year:", AVAILABLE_YEARS, index=len(AVAILABLE_YEARS)-1)
        
    with col2:
        with st.spinner("Loading competitions..."):
            competitions = get_competition_links(selected_year)
            
        if competitions:
            comp_titles = [c['title'] for c in competitions]
            selected_comp_title = st.selectbox("2. Select Competition:", comp_titles)
            
            # Find the URL for the selected competition
            selected_comp_url = next(c['url'] for c in competitions if c['title'] == selected_comp_title)
        else:
            st.warning(f"No competitions found for {selected_year}.")
            selected_comp_url = None
            
    with col3:
        if selected_comp_url:
            with st.spinner("Loading events..."):
                pdfs = get_pdf_links(selected_comp_url)
                
            if pdfs:
                pdf_names = [p['name'] for p in pdfs]
                selected_pdf_name = st.selectbox("3. Select Event Category:", pdf_names)
                selected_pdf_url = next(p['url'] for p in pdfs if p['name'] == selected_pdf_name)
            else:
                st.warning("No events found for this competition.")
                selected_pdf_url = None

    if selected_comp_url and 'selected_pdf_url' in locals() and selected_pdf_url:
        if st.button("Load Results", type="primary"):
            with st.spinner(f"Downloading and parsing {selected_pdf_name}..."):
                pdf_data = download_pdf(selected_pdf_url)
                if pdf_data:
                    df = extract_tables_from_pdf(pdf_data)
                    if not df.empty:
                        st.success(f"Loaded data for: **{selected_pdf_name}**")
                        
                        # Reorder columns for better readability
                        display_cols = ['Comp No.', 'Clean Athlete Name', 'Shooter ID', 'State'] + [c for c in df.columns if c not in ['Comp No.', 'Clean Athlete Name', 'Shooter ID', 'State', 'Athlete Name', 'Unnamed', 'Page']]
                        st.dataframe(df[[c for c in display_cols if c in df.columns]], use_container_width=True)
                        
                        csv = df.to_csv(index=False).encode('utf-8')
                        st.download_button("Download CSV", csv, f"{selected_pdf_name}.csv", "text/csv")
                    else:
                        st.warning("Could not extract table data from the PDF.")


with tab2:
    st.header("Search for a Shooter")
    st.write("Search by Name, Comp No., Shooter ID, or State across a specific event.")
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        search_year = st.selectbox("1. Select Year:", AVAILABLE_YEARS, index=len(AVAILABLE_YEARS)-1, key="search_year")
        
    with col2:
        with st.spinner("Loading competitions..."):
            search_competitions = get_competition_links(search_year)
            
        if search_competitions:
            search_comp_titles = [c['title'] for c in search_competitions]
            search_comp_title = st.selectbox("2. Select Competition:", search_comp_titles, key="search_comp")
            search_comp_url = next(c['url'] for c in search_competitions if c['title'] == search_comp_title)
        else:
            st.warning(f"No competitions found for {search_year}.")
            search_comp_url = None
            
    with col3:
        if search_comp_url:
            with st.spinner("Loading events..."):
                search_pdfs = get_pdf_links(search_comp_url)
                
            if search_pdfs:
                search_pdf_names = [p['name'] for p in search_pdfs]
                search_pdf_name = st.selectbox("3. Select Event Category:", search_pdf_names, key="search_pdf")
                search_pdf_url = next(p['url'] for p in search_pdfs if p['name'] == search_pdf_name)
            else:
                st.warning("No events found.")
                search_pdf_url = None
                
    if search_comp_url and 'search_pdf_url' in locals() and search_pdf_url:
        st.markdown("---")
        shooter_query = st.text_input("4. Enter Search Term (Name, Comp No., Shooter ID, or State):", 
                                      placeholder="e.g., SURYANSH, 4902, SHM1908201101, or U.P.")
        
        if st.button("Search Shooter", type="primary"):
            if not shooter_query:
                st.warning("Please enter a search term.")
            else:
                with st.spinner(f"Searching in {search_pdf_name}..."):
                    pdf_data = download_pdf(search_pdf_url)
                    
                    if pdf_data:
                        df = extract_tables_from_pdf(pdf_data, search_query=shooter_query)
                        
                        if not df.empty:
                            st.success(f"Found {len(df)} matching record(s) in **{search_pdf_name}**!")
                            
                            display_cols = ['Comp No.', 'Clean Athlete Name', 'Shooter ID', 'State'] + [c for c in df.columns if c not in ['Comp No.', 'Clean Athlete Name', 'Shooter ID', 'State', 'Athlete Name', 'Unnamed', 'Page']]
                            st.dataframe(df[[c for c in display_cols if c in df.columns]], use_container_width=True)
                        else:
                            st.info(f"No results found for '{shooter_query}'. Try a different search term.")
