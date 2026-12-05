import pandas as pd
import logging
from dataclasses import dataclass, field
from typing import List, Dict

logger = logging.getLogger(__name__)

@dataclass
class Team:
    name: str
    budget: float
    squad: List[Dict] = field(default_factory=list)
    max_squad_size: int = 25
    min_squad_size: int = 18
    needs: Dict[str, int] = field(default_factory=lambda: {"Batsman": 5, "Bowler": 5, "All-Rounder": 3, "Wicketkeeper": 2})

    def can_afford(self, price):
        # Must reserve money for minimum squad size
        slots_to_fill = self.min_squad_size - len(self.squad) - 1 # -1 for current player
        min_price_per_player = 2000000 # 20 Lakhs
        reserved_budget = max(0, slots_to_fill * min_price_per_player)
        return (self.budget - price) >= reserved_budget

    def add_player(self, player, price):
        self.squad.append(player)
        self.budget -= price
        # Update needs (simplified logic)
        role = player.get('role', 'Unknown')
        if role in self.needs:
            self.needs[role] = max(0, self.needs[role] - 1)

class AuctionSimulator:
    def __init__(self, players_df, teams_config):
        self.players = players_df.to_dict('records')
        self.teams = [Team(name=t['name'], budget=t['budget']) for t in teams_config]
        self.sold_players = []
        self.unsold_players = []

    def simulate(self):
        logger.info("Starting Deterministic Auction Simulation...")
        
        # Sort players by value (better players come first? or random?)
        # Real auction sets are by role. We'll sort by predicted price descending to simulate "Marquee" sets first.
        self.players.sort(key=lambda x: x['predicted_price'], reverse=True)
        
        for player in self.players:
            winner, price = self.auction_player(player)
            if winner:
                player['sold_price'] = price
                player['sold_to'] = winner.name
                self.sold_players.append(player)
                logger.info(f"SOLD: {player['player_name']} to {winner.name} for {price:,.0f}")
            else:
                self.unsold_players.append(player)
                logger.info(f"UNSOLD: {player['player_name']}")
                
        return pd.DataFrame(self.sold_players)

    def auction_player(self, player):
        # Determine interested teams
        interested_teams = []
        base_price = player.get('base_price', 2000000)
        predicted_price = player.get('predicted_price', base_price)
        
        # Market Dynamics: Inflation/Scarcity
        # If many teams need this role, price increases.
        role = player.get('role', 'Unknown') # Need to ensure role is in data
        
        for team in self.teams:
            if len(team.squad) >= team.max_squad_size:
                continue
                
            # Deterministic Interest Calculation
            interest_score = 0
            
            # 1. Need for Role
            if team.needs.get(role, 0) > 0:
                interest_score += 50
            
            # 2. Budget Availability (Rich teams bid more)
            if team.budget > 200000000: # > 20 Cr
                interest_score += 20
                
            # 3. Player Quality (Predicted Price)
            if predicted_price > 50000000: # > 5 Cr
                interest_score += 30
                
            if interest_score > 50 and team.can_afford(base_price):
                # Calculate Max Bid for this team
                # Strict constraint: Don't spend more than X% of budget on one player unless desperate
                max_bid = min(team.budget, predicted_price * 1.2) # Cap at 120% of valuation
                interested_teams.append((team, max_bid))
        
        if not interested_teams:
            return None, 0
            
        # Sort by max_bid
        interested_teams.sort(key=lambda x: x[1], reverse=True)
        
        winner_team, winner_max_bid = interested_teams[0]
        
        # Determine Winning Price
        # Price is 2nd highest bid + increment
        if len(interested_teams) > 1:
            runner_up_team, runner_up_bid = interested_teams[1]
            winning_price = runner_up_bid + 500000 # 5 Lakh increment
            # Cap at winner's max bid
            winning_price = min(winning_price, winner_max_bid)
        else:
            winning_price = base_price
            
        # Final check
        if winner_team.can_afford(winning_price):
            winner_team.add_player(player, winning_price)
            return winner_team, winning_price
        else:
            return None, 0
