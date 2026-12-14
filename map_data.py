MAP_COLS = 30
MAP_ROWS = 16


FLOOR = 0
WALL = 1
BREAKABLE_WALL = 2
PLAYER1_SPAWN = 5
PLAYER2_SPAWN = 6


def create_empty_map():
    game_map = [
        [FLOOR for _ in range(MAP_COLS)]
        for _ in range(MAP_ROWS)
    ]

    for x in range(MAP_COLS):
        game_map[0][x] = WALL
        game_map[MAP_ROWS - 1][x] = WALL

    for y in range(MAP_ROWS):
        game_map[y][0] = WALL
        game_map[y][MAP_COLS - 1] = WALL

    game_map[2][2] = PLAYER1_SPAWN
    game_map[13][27] = PLAYER2_SPAWN

    return game_map



def horizontal_wall(game_map, y, start_x, end_x, tile_type):
    for x in range(start_x, end_x + 1):
        game_map[y][x] = tile_type



def vertical_wall(game_map, x, start_y, end_y, tile_type):
    for y in range(start_y, end_y + 1):
        game_map[y][x] = tile_type




def create_maze_map():
    game_map = create_empty_map()


    horizontal_wall(game_map, 3, 4, 11, WALL)
    horizontal_wall(game_map, 6, 2, 8, WALL)
    horizontal_wall(game_map, 9, 5, 13, WALL)
    horizontal_wall(game_map, 12, 2, 10, WALL)

    horizontal_wall(game_map, 3, 18, 25, WALL)
    horizontal_wall(game_map, 6, 21, 27, WALL)
    horizontal_wall(game_map, 9, 16, 24, WALL)
    horizontal_wall(game_map, 12, 19, 27, WALL)


    vertical_wall(game_map, 7, 4, 5, WALL)
    vertical_wall(game_map, 12, 7, 8, WALL)
    vertical_wall(game_map, 16, 4, 7, WALL)
    vertical_wall(game_map, 22, 7, 8, WALL)


    horizontal_wall(game_map, 5, 13, 16, WALL)
    horizontal_wall(game_map, 10, 13, 16, WALL)
    vertical_wall(game_map, 14, 6, 9, WALL)
    vertical_wall(game_map, 15, 6, 9, WALL)


    game_map[3][7] = FLOOR
    game_map[6][5] = FLOOR
    game_map[9][9] = FLOOR
    game_map[12][6] = FLOOR

    game_map[3][22] = FLOOR
    game_map[6][24] = FLOOR
    game_map[9][20] = FLOOR
    game_map[12][23] = FLOOR

    return game_map




def create_destruction_map():
    game_map = create_empty_map()


    horizontal_wall(game_map, 4, 5, 11, BREAKABLE_WALL)
    horizontal_wall(game_map, 11, 18, 24, BREAKABLE_WALL)

    vertical_wall(game_map, 8, 5, 9, BREAKABLE_WALL)
    vertical_wall(game_map, 21, 6, 10, BREAKABLE_WALL)


    horizontal_wall(game_map, 7, 13, 16, WALL)
    vertical_wall(game_map, 14, 5, 6, WALL)
    vertical_wall(game_map, 15, 8, 9, WALL)

    game_map[3][14] = WALL
    game_map[3][15] = WALL
    game_map[12][14] = WALL
    game_map[12][15] = WALL

    game_map[6][4] = BREAKABLE_WALL
    game_map[9][25] = BREAKABLE_WALL

    return game_map




def create_open_map():
    game_map = create_empty_map()

    game_map[4][5] = WALL
    game_map[4][6] = WALL
    game_map[5][5] = WALL
    game_map[10][5] = WALL
    game_map[10][6] = WALL
    game_map[11][6] = WALL


    game_map[4][23] = WALL
    game_map[4][24] = WALL
    game_map[5][24] = WALL
    game_map[10][23] = WALL
    game_map[10][24] = WALL
    game_map[11][23] = WALL


    game_map[6][13] = WALL
    game_map[6][16] = WALL
    game_map[9][13] = WALL
    game_map[9][16] = WALL

    game_map[7][9] = BREAKABLE_WALL
    game_map[8][20] = BREAKABLE_WALL

    return game_map



MAP_DATA = {
    "maze": create_maze_map(),
    "destruction": create_destruction_map(),
    "open": create_open_map()
}