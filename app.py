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
                # Clean up the text (remove leading numbers/dots)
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

def get_pdf_links(competition_url):
    """Goes to the competition detail page and extracts PDF links."""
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
                
                pdf_links.append({"name": a_tag.text.strip(), "url": full_pdf_url})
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
                    
                # The first row is usually the header
                headers = table[0]
                # Clean headers (remove newlines, None values)
                headers = [str(h).replace('\n', ' ').strip() if h else f"Col_{i}" for i, h in enumerate(headers)]
                
                # Process data rows
                for row in table[1:]:
                    # Skip empty rows
                    if not any(row): continue
                    
                    # Create dictionary for the row
                    row_dict = dict(zip(headers, row))
                    row_dict['Page'] = page_num
                    
                    # --- NRAI Specific Logic ---
                    # Often the name is mixed with the ID in a single cell with a newline.
                    # Example: "MUKUND MIDHVAN SABARINATH \n (SHM2312201301)"
                    name_col = 'Athlete Name'
                    if name_col in row_dict and row_dict[name_col]:
                        raw_name = str(row_dict[name_col])
                        # Split by newline
                        parts = raw_name.split('\n')
                        row_dict['Athlete Name'] = parts[0].strip()
                        if len(parts) > 1:
                            row_dict['Comp No.'] = parts[1].strip().replace('(', '').replace(')', '')
                    
                    # Filter Logic for Shooter Search
                    if target_name or target_id:
                        match = False
                        if target_name and target_name.lower() in str(row_dict.get('Athlete Name', '')).lower():
                            match = True
                        if target_id and target_id.lower() in str(row_dict.get('Comp No.', '')).lower():
                            match = True
                            
                        if match:
                            all_extracted_data.append(row_dict)
                    else:
                        # If no filter, add everything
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
    # Get list of titles for the dropdown
    comp_titles = [c['title'] for c in competitions]

    tab1, tab2 = st.tabs(["📊 View Competition Results", "🔍 Search Shooter"])

    with tab1:
        st.header("View Competition Results")
        st.write("Select a competition to download and view the first available result PDF.")
        
        selected_comp_title = st.selectbox("Select Competition:", comp_titles, key="comp_view")
        
        if st.button("Load Results", type="primary", key="btn_view"):
            selected_comp = find_competition(selected_comp_title, competitions)
            
            with st.spinner("Finding PDFs..."):
                pdfs = get_pdf_links(selected_comp['url'])
                
            if not pdfs:
                st.error("No PDFs found for this competition.")
            else:
                st.success(f"Found {len(pdfs)} PDFs. Loading: **{pdfs[0]['name']}**")
                
                with st.spinner("Downloading and parsing PDF..."):
                    pdf_data = download_pdf(pdfs[0]['url'])
                    if pdf_data:
                        df = extract_tables_from_pdf(pdf_data)
                        if not df.empty:
                            st.dataframe(df, use_container_width=True)
                            # Option to download as CSV
                            csv = df.to_csv(index=False).encode('utf-8')
                            st.download_button("Download CSV", csv, "results.csv", "text/csv")
                        else:
                            st.warning("Could not extract table data from the PDF.")

    with tab2:
        st.header("Search for a Shooter")
        st.write("Find specific scores for a shooter across all pages of a competition PDF.")
        
        col1, col2 = st.columns(2)
        with col1:
            selected_comp_search = st.selectbox("Select Competition:", comp_titles, key="comp_search")
        with col2:
            shooter_query = st.text_input("Enter Shooter Name or Comp No. (e.g., 'SIDDHARTH' or '5187')")
            
        if st.button("Search Shooter", type="primary", key="btn_search"):
            if not shooter_query:
                st.warning("Please enter a shooter name or ID.")
            else:
                selected_comp = find_competition(selected_comp_search, competitions)
                
                with st.spinner("Finding PDFs..."):
                    pdfs = get_pdf_links(selected_comp['url'])
                    
                if not pdfs:
                    st.error("No PDFs found for this competition.")
                else:
                    with st.spinner("Downloading PDF and searching..."):
                        # For POC, we search the first PDF. 
                        # In production, you might want to loop through ALL pdfs for this competition.
                        pdf_data = download_pdf(pdfs[0]['url'])
                        
                        if pdf_data:
                            # Pass the query to filter
                            df = extract_tables_from_pdf(pdf_data, target_name=shooter_query, target_id=shooter_query)
                            
                            if not df.empty:
                                st.success(f"Found {len(df)} matching record(s) in {pdfs[0]['name']}!")
                                st.dataframe(df, use_container_width=True)
                            else:
                                st.info(f"No results found for '{shooter_query}' in this PDF. Try a different spelling or ID.")
                                st.caption("Note: This POC only searches the first PDF of the competition. Some events have multiple PDFs (e.g., Qualification, Finals).")
