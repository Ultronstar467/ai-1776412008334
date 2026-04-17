from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Tuple, Dict
import random
import uuid
import time

app = FastAPI()

# CORS configuration: Allows the frontend (running on a different port or domain) to communicate with the backend.
origins = ["http://localhost:8000", "http://127.0.0.1:8000"] # Allow self for testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins for simplicity in development. In production, specify frontend URL.
    allow_credentials=True,
    allow_methods=["*"],  # Allow all methods (GET, POST, etc.)
    allow_headers=["*"],  # Allow all headers
)

# Game configuration constants
BOARD_WIDTH = 20
BOARD_HEIGHT = 20
INITIAL_SNAKE_LENGTH = 3
INITIAL_SPEED_MS = 250  # Initial game speed in milliseconds (higher value means slower game)
SPEED_DECREMENT_MS = 10  # Amount to decrease speed by (increase difficulty)
FOOD_TO_SPEED_UP = 3    # Every N food items, speed up the game
MIN_SPEED_MS = 80       # Minimum game speed (maximum difficulty)

class GameState(BaseModel):
    game_id: str
    score: int
    snake: List[Tuple[int, int]]  # List of (x, y) coordinates for snake segments, head is at snake[0]
    food: Tuple[int, int]         # (x, y) coordinate of the food
    direction: str                # Current direction: "UP", "DOWN", "LEFT", "RIGHT"
    game_over: bool
    board_width: int = BOARD_WIDTH
    board_height: int = BOARD_HEIGHT
    speed_ms: int = INITIAL_SPEED_MS  # The current game loop speed for the frontend
    last_tick_time: float             # time.time() of the last successful game state update on the backend

    def generate_food(self):
        """Generates a new random food position, ensuring it's not on the snake."""
        while True:
            x = random.randint(0, self.board_width - 1)
            y = random.randint(0, self.board_height - 1)
            if (x, y) not in self.snake:
                self.food = (x, y)
                break

    def reset(self):
        """Resets the game state to initial conditions."""
        self.score = 0
        # Snake starts in the middle, facing up
        start_x = self.board_width // 2
        start_y = self.board_height // 2
        self.snake = [
            (start_x, start_y),
            (start_x, start_y + 1),
            (start_x, start_y + 2)
        ]
        self.direction = "UP"
        self.game_over = False
        self.generate_food()
        self.speed_ms = INITIAL_SPEED_MS
        self.last_tick_time = time.time() # Initialize last tick time

# In-memory storage for active game states. In a real application, this would be a database.
games: Dict[str, GameState] = {}

class DirectionUpdate(BaseModel):
    direction: str

@app.post("/game/start", response_model=GameState)
async def start_game():
    """
    Initializes a new Snake game session and returns its initial state.
    """
    game_id = str(uuid.uuid4())
    game = GameState(game_id=game_id, score=0, snake=[], food=(0,0), direction="UP", game_over=False, last_tick_time=time.time())
    game.reset() # Calls the reset method to populate initial snake, food, etc.
    games[game_id] = game
    return game

@app.post("/game/{game_id}/direction")
async def update_direction(game_id: str, update: DirectionUpdate):
    """
    Updates the snake's intended direction for a given game.
    Prevents immediate reversal (e.g., UP to DOWN).
    """
    game = games.get(game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    if game.game_over:
        return {"message": "Game is over, cannot change direction."}

    current_direction = game.direction
    new_direction = update.direction

    # Prevent snake from reversing direction instantly
    if (current_direction == "UP" and new_direction == "DOWN") or \
       (current_direction == "DOWN" and new_direction == "UP") or \
       (current_direction == "LEFT" and new_direction == "RIGHT") or \
       (current_direction == "RIGHT" and new_direction == "LEFT"):
        return {"message": "Cannot reverse direction instantly.", "direction": game.direction}

    game.direction = new_direction
    return {"message": "Direction updated", "direction": game.direction}

@app.post("/game/{game_id}/tick", response_model=GameState)
async def game_tick(game_id: str):
    """
    Processes one game tick: moves the snake, checks for collisions,
    handles food consumption, and updates score and difficulty.
    This function respects the `speed_ms` to control the actual game speed.
    """
    game = games.get(game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    # If game is over, just return the current state
    if game.game_over:
        return game

    # Implement backend-controlled game speed to ensure consistent tick rate
    current_time = time.time()
    if current_time - game.last_tick_time < game.speed_ms / 1000.0:
        # Not enough time has passed for a new tick, return current state without processing
        return game

    # Enough time has passed, process the game tick
    game.last_tick_time = current_time

    head_x, head_y = game.snake[0]
    new_head = (head_x, head_y)

    # Calculate new head position based on current direction
    if game.direction == "UP":
        new_head = (head_x, head_y - 1)
    elif game.direction == "DOWN":
        new_head = (head_x, head_y + 1)
    elif game.direction == "LEFT":
        new_head = (head_x - 1, head_y)
    elif game.direction == "RIGHT":
        new_head = (head_x + 1, head_y)

    # Check for wall collisions
    if not (0 <= new_head[0] < game.board_width and 0 <= new_head[1] < game.board_height):
        game.game_over = True
        return game

    # Check if new_head is food
    food_eaten = (new_head == game.food)

    # Check for self-collision
    for i, segment in enumerate(game.snake):
        if new_head == segment:
            # If the new_head is the current tail segment, and food is NOT eaten,
            # it means the tail will move out of the way, so it's not a collision.
            # Otherwise (new_head is not tail, or food IS eaten), it's a collision.
            if i == len(game.snake) - 1 and not food_eaten:
                pass # Snake moves into its previous tail position which will vacate
            else:
                game.game_over = True
                return game

    # If no collision, move snake
    game.snake.insert(0, new_head) # Add new head

    if food_eaten:
        game.score += 1
        game.generate_food()
        # Increase difficulty (decrease speed_ms) every FOOD_TO_SPEED_UP items
        if game.score > 0 and game.score % FOOD_TO_SPEED_UP == 0:
            game.speed_ms = max(MIN_SPEED_MS, game.speed_ms - SPEED_DECREMENT_MS)
    else:
        game.snake.pop() # Remove tail if no food was eaten (snake moves normally)

    return game

from fastapi.responses import HTMLResponse

@app.get("/", response_class=HTMLResponse)
def home():
    return open("index.html").read()
