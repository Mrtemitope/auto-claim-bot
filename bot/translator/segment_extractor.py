from loguru import logger
from playwright.async_api import Page

class SegmentExtractor:
    def __init__(self, page: Page):
        self.page = page

    async def extract_segments(self) -> list:
        """
        Extracts all Source (JP) and Target (ZH) segments from the Web Editor grid.
        Returns a list of dictionaries: [{'id': 1, 'source': '...', 'target': '...'}, ...]
        """
        logger.info(" Extracting segments from Web Editor...")
        
        extraction_script = """
        () => {
            const segments = [];
            
            const rows = document.querySelectorAll('tr, [class*="row"], [class*="segment"]');
            
            let idCounter = 1;
            
            rows.forEach(row => {
                const text = row.innerText;
                
                if (text && text.length > 5 && !text.includes("Filter Source")) {
                    
                    const cells = row.querySelectorAll('td, [class*="cell"], [class*="source"], [class*="target"]');
                    
                    let sourceText = "";
                    let targetText = "";
                    
                    const sourceEl = row.querySelector('[lang="ja-jp"], [class*="ja-jp"], [class*="source"]');
                    const targetEl = row.querySelector('[lang="zh-cn"], [class*="zh-cn"], [class*="target"]');
                    
                    if (sourceEl) sourceText = sourceEl.innerText.trim();
                    if (targetEl) targetText = targetEl.innerText.trim();
                    
                    if (!sourceText && !targetText) {
                        if (/^\\d+/.test(text.trim())) {
                        }
                    }
                    
                    if (sourceText && sourceText.length > 0) {
                        segments.push({
                            id: idCounter,
                            source: sourceText,
                            target: targetText
                        });
                        idCounter++;
                    }
                }
            });
            
            return segments;
        }
        """
        
        try:
            segments = await self.page.evaluate(extraction_script)
            logger.info(f" Extracted {len(segments)} segments.")
            
            if segments:
                logger.debug(f"First Segment Source: {segments[0]['source'][:50]}...")
                logger.debug(f"First Segment Target: {segments[0]['target'][:50]}...")
                
            return segments
            
        except Exception as e:
            logger.error(f" JavaScript extraction failed: {e}")
            return []