import pandas as pd
import numpy as np
import joblib
import os
import logging
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import RandomizedSearchCV

logger = logging.getLogger(__name__)

class ModelTrainer:
    def __init__(self, model_dir="ipl_system/artifacts"):
        self.model_dir = model_dir
        os.makedirs(self.model_dir, exist_ok=True)
        self.models = {}
        self.best_model = None
        self.feature_cols = []
        
    def train(self, X_train, y_train, X_test, y_test, feature_cols):
        self.feature_cols = feature_cols
        logger.info(f"Training models with features: {feature_cols}")
        
        # 1. Random Forest
        logger.info("Training Random Forest...")
        rf = RandomForestRegressor(n_estimators=200, random_state=42, n_jobs=-1)
        rf.fit(X_train, y_train)
        self.evaluate("RandomForest", rf, X_test, y_test)
        self.models["RandomForest"] = rf
        
        # 2. Gradient Boosting (XGBoost alternative)
        logger.info("Training Gradient Boosting...")
        gb = GradientBoostingRegressor(n_estimators=200, random_state=42)
        gb.fit(X_train, y_train)
        self.evaluate("GradientBoosting", gb, X_test, y_test)
        self.models["GradientBoosting"] = gb
        
        # Select Best Model (Simple heuristic: best R2)
        # In a real system, we'd use cross-validation scores here.
        rf_score = r2_score(y_test, rf.predict(X_test))
        gb_score = r2_score(y_test, gb.predict(X_test))
        
        if rf_score > gb_score:
            self.best_model = rf
            logger.info("Selected Random Forest as the best model.")
        else:
            self.best_model = gb
            logger.info("Selected Gradient Boosting as the best model.")
            
        self.save_model()
        
    def evaluate(self, name, model, X_test, y_test):
        preds = model.predict(X_test)
        mae = mean_absolute_error(y_test, preds)
        rmse = np.sqrt(mean_squared_error(y_test, preds))
        r2 = r2_score(y_test, preds)
        
        logger.info(f"--- {name} Evaluation ---")
        logger.info(f"MAE: {mae:,.2f}")
        logger.info(f"RMSE: {rmse:,.2f}")
        logger.info(f"R2 Score: {r2:.4f}")
        
        return {"MAE": mae, "RMSE": rmse, "R2": r2}

    def save_model(self):
        if self.best_model:
            path = os.path.join(self.model_dir, "best_model.pkl")
            joblib.dump(self.best_model, path)
            logger.info(f"Best model saved to {path}")
            
            # Save feature names
            joblib.dump(self.feature_cols, os.path.join(self.model_dir, "features.pkl"))

    def load_model(self):
        path = os.path.join(self.model_dir, "best_model.pkl")
        if os.path.exists(path):
            self.best_model = joblib.load(path)
            self.feature_cols = joblib.load(os.path.join(self.model_dir, "features.pkl"))
            logger.info(f"Model loaded from {path}")
        else:
            logger.warning("No model found to load.")

    def predict_with_uncertainty(self, X):
        """
        Returns predictions with confidence intervals.
        Only works well for Random Forest.
        For Gradient Boosting, we return 0 uncertainty or implement Quantile Regression separately.
        """
        if not self.best_model:
            self.load_model()
            
        if isinstance(self.best_model, RandomForestRegressor):
            # Tree variance method
            preds = []
            for estimator in self.best_model.estimators_:
                preds.append(estimator.predict(X))
            preds = np.array(preds)
            
            mean_pred = np.mean(preds, axis=0)
            std_pred = np.std(preds, axis=0)
            
            # 95% Confidence Interval
            lower_bound = mean_pred - 1.96 * std_pred
            upper_bound = mean_pred + 1.96 * std_pred
            
            return mean_pred, lower_bound, upper_bound, std_pred
            
        else:
            # Fallback for other models (Point prediction)
            pred = self.best_model.predict(X)
            return pred, pred, pred, np.zeros_like(pred)

    def get_feature_importance(self):
        if hasattr(self.best_model, "feature_importances_"):
            return dict(zip(self.feature_cols, self.best_model.feature_importances_))
        return {}
