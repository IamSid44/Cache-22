/* The board support Embench asks for. The testbench counts the cycles of the
   whole run, so there is no timer to start or stop. */
void initialise_board(void) {}
void start_trigger(void) {}
void stop_trigger(void) {}

/* The maths library reports errors here. */
int *__errno(void) { static int error; return &error; }
