import pandas as pd
from sqlalchemy import create_engine
from sklearn.model_selection import train_test_split
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error
from sklearn.impute import SimpleImputer
import numpy as np
import joblib
import os

# Database connection
DB_NAME = "ipl_auction_prediction"
DB_USER = os.environ.get("USER")
DATABASE_URL = f"postgresql://{DB_USER}@localhost:5432/{DB_NAME}"
engine = create_engine(DATABASE_URL)

def train_model():
    print("Loading data from database...")
    # Load the consolidated table
    df = pd.read_sql("SELECT * FROM ml_features_final", engine)
    
    # Filter for Training Data (Historical)
    train_df = df[df['dataset_type'] == 'train'].copy()
    predict_df = df[df['dataset_type'] == 'predict'].copy()
    
    print(f"Training Data Size: {len(train_df)}")
    print(f"Prediction Data Size: {len(predict_df)}")

    # Define Features and Target
    # Ensure these EXACT names are used in app.py
    features = ["matches_played", "total_runs", "total_wickets", "total_catches", "base_price"]
    
    print("Features used:", features)

    # Handle missing base_price for training
    # In historical data, base_price might be missing. We'll fill it with a default or mean.
    # For robust training, let's use SimpleImputer on ALL features.
    
    X = train_df[features]
    y = train_df["sold_price"]
    
    # Impute missing values
    # IMPORTANT: base_price is completely missing in historical data (Training Set)
    # To fix this, we will fill it with a default value (e.g., 20 Lakhs = 2000000) for training
    # This allows the model to accept 'base_price' as a feature during prediction
    
    X['base_price'] = X['base_price'].fillna(2000000)
    
    imputer = SimpleImputer(strategy='mean')
    # Use DataFrame to keep column names
    X = pd.DataFrame(imputer.fit_transform(X), columns=features)

    # Train-Test Split
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    # Advanced Model - Random Forest
    print("Training Random Forest...")
    rf = RandomForestRegressor(n_estimators=200, random_state=42)
    rf.fit(X_train, y_train)

    # Evaluation
    def evaluate(model, X_test, y_test):
        preds = model.predict(X_test)
        return {
            "R2": r2_score(y_test, preds),
            "MAE": mean_absolute_error(y_test, preds),
            "RMSE": np.sqrt(mean_squared_error(y_test, preds))
        }

    rf_metrics = evaluate(rf, X_test, y_test)
    print("Random Forest Metrics:", rf_metrics)

    # Save Model
    joblib.dump(rf, "auction_price_model.pkl")
    # Copy to web folder
    joblib.dump(rf, "ipl-auction-web/auction_price_model.pkl")
    print("\nModel saved to 'auction_price_model.pkl' and 'ipl-auction-web/auction_price_model.pkl'")

if __name__ == "__main__":
    train_model()
