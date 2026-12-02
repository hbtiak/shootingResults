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

st.set_page_config(page_title="NRAI Results Scraper", layout="wide")

# --- HELPER FUNCTIONS ---

@st.cache_data(show_spinner=False)
def get_competition_links():
    """Fetches the main results page and extracts all competition links."""
    try:
        response = requests.get(f"{BASE_URL}results.aspx", headers=HEADERS)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, "html.parser")
        
        links = []
        for a_tag in soup.find_all('a', href=True):
            if 'details.aspx?view=' in a_tag['href']:
                full_url = f"{BASE_URL}{a_tag['href']}"
                text = a_tag.text.strip()
                clean_text = re.sub(r'^\d+\.\s*', '', text)
                links.append({"title": clean_text, "url": full_url})
        return links
    except Exception as e:
        st.error(f"Error fetching competition links: {e}")
        return []

def find_competition(competition_keyword, links):
    """Finds the specific competition URL based on a keyword."""
    for link in links:
        if competition_keyword.lower() in link['title'].lower():
            return link
    return None

@st.cache_data(show_spinner=False)
def get_pdf_links(competition_url):
    """Goes to the competition detail page and extracts PDF links with their categories."""
    try:
        response = requests.get(competition_url, headers=HEADERS)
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
                
                # The text of the link is the event category (e.g., "50M 3P NR")
                category_name = a_tag.text.strip()
                if not category_name:
                    category_name = "Unknown Category PDF"
                    
                pdf_links.append({"name": category_name, "url": full_pdf_url})
        return pdf_links
    except Exception as e:
        st.error(f"Error fetching PDF links: {e}")
        return []

def download_pdf(url):
    """Downloads a PDF into memory."""
    try:
        response = requests.get(url, headers=HEADERS)
        response.raise_for_status()
        return io.BytesIO(response.content)
    except Exception as e:
        st.error(f"Error downloading PDF: {e}")
        return None

def extract_tables_from_pdf(pdf_bytes, target_name=None, target_id=None):
    """
    Parses the PDF and extracts tables. 
    If target_name or target_id is provided, it filters for those rows.
    """
    all_extracted_data = []
    
    with pdfplumber.open(pdf_bytes) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            # Extract tables from the page
            tables = page.extract_tables()
            
            for table in tables:
                if not table or len(table) < 2:
                    continue
                    
                # The first row is usually the header. 
                # We need to handle cases where headers span multiple lines or are None.
                raw_headers = table[0]
                headers = []
                for h in raw_headers:
                    if h is None:
                        headers.append("Col_Unnamed")
                    else:
                        # Clean up newlines and extra spaces in headers
                        cleaned = str(h).replace('\n', ' ').strip()
                        headers.append(cleaned)
                
                # Ensure headers are unique to avoid dict overwriting issues
                unique_headers = []
                for i, h in enumerate(headers):
                    if h in unique_headers:
                        unique_headers.append(f"{h}_{i}")
                    else:
                        unique_headers.append(h)
                
                # Process data rows
                for row in table[1:]:
                    if not any(row): continue # Skip empty rows
                    
                    row_dict = dict(zip(unique_headers, row))
                    row_dict['Page'] = page_num
                    
                    # --- NRAI Specific Logic for Shooter ID/Name ---
                    # Example cell: "MUKUND MIDHVAN SABARINATH \n (SHM2312201301)"
                    name_col = 'Athlete Name'
                    comp_col = 'Comp No.'
                    
                    # Check if Athlete Name contains the Comp No in brackets
                    if name_col in row_dict and row_dict[name_col]:
                        raw_name = str(row_dict[name_col])
                        if '\n' in raw_name:
                            parts = raw_name.split('\n')
                            row_dict['Athlete Name'] = parts[0].strip()
                            # If Comp No column is empty, extract from here
                            if comp_col in row_dict and not row_dict[comp_col]:
                                row_dict['Comp No.'] = parts[1].strip().replace('(', '').replace(')', '')

                    # Filter Logic
                    if target_name or target_id:
                        match = False
                        # Safe string conversion
                        current_name = str(row_dict.get('Athlete Name', '')).lower()
                        current_id = str(row_dict.get('Comp No.', '')).lower()
                        
                        if target_name and target_name.lower() in current_name:
                            match = True
                        if target_id and target_id.lower() in current_id:
                            match = True
                            
                        if match:
                            all_extracted_data.append(row_dict)
                    else:
                        all_extracted_data.append(row_dict)
                        
    return pd.DataFrame(all_extracted_data)

# --- UI LAYOUT ---

st.title("🎯 NRAI Results Extractor")
st.markdown("Fetch and analyze shooting competition results directly from the NRAI website.")

# Load links for autocomplete/search
with st.spinner("Fetching latest competitions from NRAI..."):
    competitions = get_competition_links()

if not competitions:
    st.warning("Could not load competitions from NRAI. The site might be down or blocking requests.")
else:
    comp_titles = [c['title'] for c in competitions]

    tab1, tab2 = st.tabs(["📊 View Competition Results", "🔍 Search Shooter"])

    with tab1:
        st.header("View Competition Results")
        
        # Step 1: Select Competition
        selected_comp_title = st.selectbox("1. Select Competition:", comp_titles, key="comp_view")
        
        # Step 2: Fetch Categories and Select
        selected_comp = find_competition(selected_comp_title, competitions)
        
        if selected_comp:
            with st.spinner("Fetching categories..."):
                pdfs = get_pdf_links(selected_comp['url'])
                
            if not pdfs:
                st.error("No result PDFs found for this competition.")
            else:
                # Create a list of category names for the dropdown
                pdf_names = [p['name'] for p in pdfs]
                
                selected_pdf_name = st.selectbox("2. Select Event Category:", pdf_names, key="cat_view")
                
                if st.button("Load Results", type="primary", key="btn_view"):
                    # Find the selected PDF URL
                    selected_pdf = next((p for p in pdfs if p['name'] == selected_pdf_name), None)
                    
                    if selected_pdf:
                        with st.spinner(f"Downloading and parsing {selected_pdf['name']}..."):
                            pdf_data = download_pdf(selected_pdf['url'])
                            if pdf_data:
                                df = extract_tables_from_pdf(pdf_data)
                                if not df.empty:
                                    st.success(f"Loaded data for: **{selected_pdf['name']}**")
                                    st.dataframe(df, use_container_width=True)
                                    
                                    # Option to download as CSV
                                    csv = df.to_csv(index=False).encode('utf-8')
                                    st.download_button("Download CSV", csv, f"{selected_pdf['name']}.csv", "text/csv")
                                else:
                                    st.warning("Could not extract table data from the PDF. It might be an image-based PDF or an unsupported format.")

    with tab2:
        st.header("Search for a Shooter")
        st.write("Find specific scores for a shooter in a specific event category.")
        
        col1, col2 = st.columns(2)
        with col1:
            # Step 1: Select Competition
            selected_comp_search = st.selectbox("1. Select Competition:", comp_titles, key="comp_search")
            
            # Step 2: Fetch Categories and Select
            selected_comp_search_obj = find_competition(selected_comp_search, competitions)
            
            if selected_comp_search_obj:
                with st.spinner("Fetching categories..."):
                    pdfs_search = get_pdf_links(selected_comp_search_obj['url'])
                
                if pdfs_search:
                    pdf_names_search = [p['name'] for p in pdfs_search]
                    selected_pdf_name_search = st.selectbox("2. Select Event Category:", pdf_names_search, key="cat_search")
                else:
                    st.warning("No categories found.")
                    selected_pdf_name_search = None

        with col2:
            # Step 3: Input Shooter Query
            shooter_query = st.text_input("3. Enter Shooter Name or Comp No.:", placeholder="e.g., SIDDHARTH or 5187")
            
        if st.button("Search Shooter", type="primary", key="btn_search"):
            if not shooter_query:
                st.warning("Please enter a shooter name or ID.")
            elif not selected_comp_search_obj or not pdfs_search:
                st.warning("Please ensure a valid competition and category are selected.")
            else:
                selected_pdf_search = next((p for p in pdfs_search if p['name'] == selected_pdf_name_search), None)
                
                if selected_pdf_search:
                    with st.spinner(f"Searching in {selected_pdf_search['name']}..."):
                        pdf_data = download_pdf(selected_pdf_search['url'])
                        
                        if pdf_data:
                            # Pass the query to filter both Name and ID
                            df = extract_tables_from_pdf(pdf_data, target_name=shooter_query, target_id=shooter_query)
                            
                            if not df.empty:
                                st.success(f"Found {len(df)} matching record(s) in **{selected_pdf_search['name']}**!")
                                st.dataframe(df, use_container_width=True)
                            else:
                                st.info(f"No results found for '{shooter_query}' in this category. Try a different spelling or ID.")
