import pandas as pd
from sqlalchemy import create_engine
import os
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class DataLoader:
    def __init__(self, db_name="ipl_auction_prediction"):
        self.db_user = os.environ.get("USER", "vishnu")
        self.db_url = f"postgresql://{self.db_user}@localhost:5432/{db_name}"
        self.engine = create_engine(self.db_url)

    def load_features(self, table_name="yearly_player_stats_table"):
        """Loads yearly feature data from the database."""
        try:
            logger.info(f"Loading data from {table_name}...")
            df = pd.read_sql(f"SELECT * FROM {table_name}", self.engine)
            logger.info(f"Successfully loaded {len(df)} records.")
            return df
        except Exception as e:
            logger.error(f"Error loading data: {e}")
            raise
