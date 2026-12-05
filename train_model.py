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
    features = ["matches_played", "total_runs", "total_wickets", "total_catches"]
    # Note: 'base_price' is often missing in historical data, so we might exclude it for training 
    # OR impute it if we had it. For now, let's stick to performance metrics as primary predictors
    # If base_price is critical, we need to ensure it's populated in historical data.
    # Given the user prompt included 'base_price', let's check if it has data.
    
    if train_df['base_price'].isnull().all():
        print("Warning: 'base_price' is empty in training data. Excluding from features.")
    else:
        features.append("base_price")

    X = train_df[features]
    y = train_df["sold_price"]
    
    # Handle missing values if any
    imputer = SimpleImputer(strategy='mean')
    X = pd.DataFrame(imputer.fit_transform(X), columns=features)

    # Train-Test Split
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    # Baseline Model - Linear Regression
    print("\nTraining Linear Regression...")
    lr = LinearRegression()
    lr.fit(X_train, y_train)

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

    lr_metrics = evaluate(lr, X_test, y_test)
    rf_metrics = evaluate(rf, X_test, y_test)

    print("\n--- Model Evaluation ---")
    print("Linear Regression:", lr_metrics)
    print("Random Forest:", rf_metrics)

    # Feature Importance
    print("\n--- Feature Importance (Random Forest) ---")
    feature_importance = pd.DataFrame({
        "feature": features,
        "importance": rf.feature_importances_
    }).sort_values(by="importance", ascending=False)
    print(feature_importance)

    # Save Model
    joblib.dump(rf, "auction_price_model.pkl")
    print("\nModel saved to 'auction_price_model.pkl'")

    # Generate Predictions for 2025
    print("\nGenerating predictions for 2025 candidates...")
    
    # Prepare Prediction Features
    X_pred = predict_df[features]
    # Handle missing base_price in prediction set (though it should be there)
    X_pred = pd.DataFrame(imputer.transform(X_pred), columns=features)
    
    predict_df['predicted_price'] = rf.predict(X_pred)
    
    # Also predict on training data for completeness
    train_df['predicted_price'] = rf.predict(X)
    
    # Combine back
    final_df = pd.concat([train_df, predict_df])
    
    # Store back to DB
    print("Saving predictions to database...")
    final_df.to_sql("ml_features_predictions", engine, if_exists="replace", index=False)
    print("✅ Predictions stored in 'ml_features_predictions' table.")

if __name__ == "__main__":
    train_model()
